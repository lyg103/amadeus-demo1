"""First L1 desktop-agent tools (milestone M1).

All tools are read-mostly, local and Windows-specific.  `run_powershell` is the
only high-risk tool in this first batch and is therefore gated by confirmation
inside AgentController.  File reads deliberately block credential/runtime
locations even when the model has a valid task.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Callable

import desktop_context
from desktop_agent import ToolRegistry, ToolSpec
from agent_ui import build_ui_tools
from agent_browser import BrowserSession, build_browser_tools

MAX_DIRECTORY_ENTRIES = 120
MAX_READ_FILE_CHARS = 8000
MAX_CLIPBOARD_READ_CHARS = 4000
_POWERSHELL_TIMEOUT_MAX = 120


def _powershell_executable() -> Path | None:
    if os.name != "nt":
        return None
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    path = (
        Path(system_root)
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )
    return path if path.is_file() else None


def _resolve_user_path(raw: Any) -> Path:
    text = str(raw or "").strip()
    if not text:
        text = str(Path.home())
    expanded = os.path.expandvars(os.path.expanduser(text))
    path = Path(expanded)
    if not path.is_absolute():
        path = Path.home() / path
    return path.resolve(strict=False)


def _blocked_read_reason(path: Path) -> str:
    """Return an error code for paths that must never be exposed to the LLM."""
    lowered_parts = [part.lower() for part in path.parts]
    if any(
        part in {"appdata", ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".petenv"}
        for part in lowered_parts
    ):
        return "blocked_sensitive_directory"
    name = path.name.lower()
    if (
        name == ".env"
        or name.startswith(".env.")
        or any(
            token in name
            for token in ("apikey", "api_key", "password", "secret", "token")
        )
    ):
        return "blocked_sensitive_file"

    app_root = Path(__file__).resolve().parent.parent
    app_private = (
        app_root / "desktop_pet" / "runtime",
        app_root / "amadeus_workspace",
    )
    for root in app_private:
        try:
            if path == root or root in path.parents:
                return "blocked_app_private_data"
        except OSError:
            pass
    if path == app_root / "desktop_pet" / "config.json":
        return "blocked_app_config"

    blocked_roots = []
    for env_name in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        value = os.environ.get(env_name)
        if value:
            blocked_roots.append(Path(value).resolve(strict=False))
    for root in blocked_roots:
        try:
            if path == root or root in path.parents:
                return "blocked_system_location"
        except OSError:
            continue
    return ""


def _json_error(error: str, **extra: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": False, "error": error}
    result.update(extra)
    return result


def _clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


def _list_directory(
    arguments: dict[str, Any], *, allow_all: bool = False
) -> dict[str, Any]:
    try:
        path = _resolve_user_path(arguments.get("path"))
        reason = "" if allow_all else _blocked_read_reason(path)
        if reason:
            return _json_error(reason)
        if not path.exists():
            return _json_error("path_not_found")
        if not path.is_dir():
            return _json_error("not_a_directory")
        limit = _clamp_int(arguments.get("max_entries"), 80, 1, MAX_DIRECTORY_ENTRIES)
        entries: list[dict[str, Any]] = []
        truncated = False
        for child in sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if not allow_all and _blocked_read_reason(child):
                continue
            if len(entries) >= limit:
                truncated = True
                break
            try:
                is_dir = child.is_dir()
                size = child.stat().st_size if child.is_file() else None
            except OSError:
                is_dir = False
                size = None
            entries.append(
                {
                    "name": child.name,
                    "type": "dir" if is_dir else "file",
                    "size": size,
                }
            )
        return {
            "ok": True,
            "path": str(path),
            "entries": entries,
            "truncated": truncated,
        }
    except PermissionError:
        return _json_error("permission_denied")
    except OSError as exc:
        return _json_error("directory_unavailable", type=type(exc).__name__)


def _read_text_file(
    arguments: dict[str, Any], *, allow_all: bool = False
) -> dict[str, Any]:
    try:
        path = _resolve_user_path(arguments.get("path"))
        reason = "" if allow_all else _blocked_read_reason(path)
        if reason:
            return _json_error(reason)
        if not path.exists():
            return _json_error("path_not_found")
        if not path.is_file():
            return _json_error("not_a_file")
        limit = _clamp_int(
            arguments.get("max_chars"), 6000, 200, 20000
        )
        max_bytes = max(4096, limit * 4)
        with path.open("rb") as handle:
            data = handle.read(max_bytes)
        if b"\x00" in data[:2048] and not (
            data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff")
        ):
            return _json_error("binary_file_not_supported")
        text: str | None = None
        for encoding in ("utf-8-sig", "gb18030", "utf-16"):
            try:
                candidate = data.decode(encoding)
                if "\x00" not in candidate:
                    text = candidate
                    break
            except (UnicodeDecodeError, LookupError):
                continue
        if text is None:
            text = data.decode("utf-8", errors="replace")
        truncated = len(text) > limit
        return {
            "ok": True,
            "path": str(path),
            "text": text[:limit],
            "truncated": truncated,
            "chars": min(len(text), limit),
        }
    except PermissionError:
        return _json_error("permission_denied")
    except OSError as exc:
        return _json_error("file_unavailable", type=type(exc).__name__)


def _open_app_or_url(arguments: dict[str, Any]) -> dict[str, Any]:
    target = str(arguments.get("target") or "").strip()
    if not target:
        return _json_error("empty_target")
    parsed = urllib.parse.urlparse(target)
    try:
        if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
            opened = bool(webbrowser.open(target))
            if not opened:
                return _json_error("browser_open_failed")
            return {"ok": True, "kind": "url", "target": target}
        if parsed.scheme and len(parsed.scheme) > 1:
            return _json_error("unsupported_url_scheme")
        expanded = Path(os.path.expandvars(os.path.expanduser(target)))
        if expanded.exists():
            os.startfile(str(expanded))  # type: ignore[attr-defined]
            return {"ok": True, "kind": "path", "target": str(expanded.resolve())}
        executable = shutil.which(target)
        if executable:
            subprocess.Popen(
                [executable],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"ok": True, "kind": "executable", "target": executable}
        return _json_error("target_not_found")
    except OSError as exc:
        return _json_error("open_failed", type=type(exc).__name__)


def _volume():
    from pycaw.pycaw import AudioUtilities

    return AudioUtilities.GetSpeakers()


def _get_volume(arguments: dict[str, Any]) -> dict[str, Any]:
    try:
        return {
            "ok": True,
            "volume_percent": round(float(_volume().volume_percent)),
        }
    except Exception as exc:
        return _json_error("audio_unavailable", type=type(exc).__name__)


def _set_volume(arguments: dict[str, Any]) -> dict[str, Any]:
    raw = arguments.get("percent")
    if isinstance(raw, bool):
        return _json_error("invalid_volume")
    try:
        percent = float(raw)
    except (TypeError, ValueError):
        return _json_error("invalid_volume")
    if percent < 0 or percent > 100:
        return _json_error("volume_out_of_range")
    try:
        device = _volume()
        before = float(device.volume_percent)
        device.volume_percent = percent
        after = float(device.volume_percent)
        return {
            "ok": True,
            "previous_percent": round(before),
            "volume_percent": round(after),
        }
    except Exception as exc:
        return _json_error("audio_unavailable", type=type(exc).__name__)


def _read_clipboard(arguments: dict[str, Any]) -> dict[str, Any]:
    try:
        import pyperclip

        text = pyperclip.paste()
    except Exception as exc:
        return _json_error("clipboard_unavailable", type=type(exc).__name__)
    if text is None:
        return _json_error("clipboard_not_text")
    text = str(text)
    limit = _clamp_int(
        arguments.get("max_chars"), 2000, 100, MAX_CLIPBOARD_READ_CHARS
    )
    return {
        "ok": True,
        "text": text[:limit],
        "truncated": len(text) > limit,
    }


def _write_clipboard(arguments: dict[str, Any]) -> dict[str, Any]:
    text = arguments.get("text")
    if not isinstance(text, str):
        return _json_error("invalid_text")
    if len(text) > 50000:
        return _json_error("text_too_long")
    try:
        import pyperclip

        pyperclip.copy(text)
        return {"ok": True, "chars": len(text)}
    except Exception as exc:
        return _json_error("clipboard_unavailable", type=type(exc).__name__)


def _run_powershell(arguments: dict[str, Any]) -> dict[str, Any]:
    command = arguments.get("command")
    if not isinstance(command, str) or not command.strip():
        return _json_error("empty_command")
    executable = _powershell_executable()
    if executable is None:
        return _json_error("powershell_unavailable")
    timeout = _clamp_int(
        arguments.get("timeout_seconds"), 30, 1, _POWERSHELL_TIMEOUT_MAX
    )
    cwd_text = str(arguments.get("cwd") or "").strip()
    cwd: Path | None = None
    if cwd_text:
        cwd = _resolve_user_path(cwd_text)
        if not cwd.is_dir():
            return _json_error("cwd_not_found")
    encoded_prefix = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
        "$OutputEncoding = [System.Text.Encoding]::UTF8;\n"
    )
    try:
        proc = subprocess.run(
            [
                str(executable),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                encoded_prefix + command,
            ],
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            timeout=timeout,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return _json_error("timeout", timeout_seconds=timeout)
    except OSError as exc:
        return _json_error("powershell_unavailable", type=type(exc).__name__)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout[:4000],
        "stderr": proc.stderr[:4000],
    }


def _preview_powershell(arguments: dict[str, Any]) -> str:
    lines = ["PowerShell 命令：", str(arguments.get("command") or "")]
    if arguments.get("cwd"):
        lines.append("工作目录：" + str(arguments.get("cwd")))
    lines.append("超时：" + str(arguments.get("timeout_seconds") or 30) + " 秒")
    return "\n".join(lines)


def build_l1_tool_registry(
    *,
    foreground_provider: Callable[[], dict[str, Any]] | None = None,
    screen_activity_provider: Callable[[], str] | None = None,
    full_permission: bool = False,
) -> ToolRegistry:
    """Create the first batch of L1 tools for a fresh agent task."""
    list_directory_execute = (
        (lambda arguments: _list_directory(arguments, allow_all=True))
        if full_permission
        else _list_directory
    )
    read_text_file_execute = (
        (lambda arguments: _read_text_file(arguments, allow_all=True))
        if full_permission
        else _read_text_file
    )

    def read_activity(arguments: dict[str, Any]) -> dict[str, Any]:
        ambient = ""
        if callable(screen_activity_provider):
            try:
                ambient = str(screen_activity_provider() or "")
            except Exception:
                ambient = ""
        return desktop_context.read_activity_context(
            foreground_provider=foreground_provider,
            ambient_context=ambient,
        )

    tools = [
        ToolSpec(
            name="read_activity_context",
            display_name="读取当前桌面活动",
            description=(
                "只读查看当前桌面：最近一个非 Amadeus 的前台应用/窗口标题、"
                "最近一次屏幕感知摘要以及系统媒体会话（正在播放的歌曲/视频）。"
                "不会操作电脑。"
            ),
            execute=read_activity,
        ),
        ToolSpec(
            name="list_directory",
            display_name="查看文件夹",
            description=(
                "列出用户电脑上一个文件夹的内容（名称、文件/目录、大小）。"
                "默认用户主目录；只读。敏感目录和系统目录会被拒绝。"
                + ("当前完全权限已开启，可访问任意路径。" if full_permission else "")
            ),
            execute=list_directory_execute,
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件夹路径，默认用户主目录"},
                    "max_entries": {"type": "integer", "minimum": 1, "maximum": 120},
                },
                "additionalProperties": False,
            },
        ),
        ToolSpec(
            name="read_text_file",
            display_name="读取文本文件",
            description=(
                "读取一个文本文件的内容（有大小限制），用于查看代码、笔记、日志等。"
                "只读；凭据、应用私有数据、系统目录等会被拒绝。"
                + ("当前完全权限已开启，可读取任意路径。" if full_permission else "")
            ),
            execute=read_text_file_execute,
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "要读取的文件路径"},
                    "max_chars": {"type": "integer", "minimum": 200, "maximum": 20000},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        ),
        ToolSpec(
            name="open_app_or_url",
            display_name="打开应用或网页",
            description=(
                "用默认浏览器打开一个 http/https 网址，或启动一个已安装的应用/打开本地文件。"
                "只接受 http/https URL、已存在的本地路径或 PATH 中的程序名。"
            ),
            execute=_open_app_or_url,
            input_schema={
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "http/https URL、本地文件路径或程序名"}
                },
                "required": ["target"],
                "additionalProperties": False,
            },
            risk="low",
        ),
        ToolSpec(
            name="get_volume",
            display_name="读取系统音量",
            description="只读获取当前默认播放设备的系统音量百分比。",
            execute=_get_volume,
        ),
        ToolSpec(
            name="set_volume",
            display_name="调整系统音量",
            description="把当前默认播放设备的系统音量设置为 0–100。",
            execute=_set_volume,
            input_schema={
                "type": "object",
                "properties": {"percent": {"type": "integer", "minimum": 0, "maximum": 100}},
                "required": ["percent"],
                "additionalProperties": False,
            },
            risk="low",
        ),
        ToolSpec(
            name="read_clipboard",
            display_name="读取剪贴板文本",
            description="只读读取当前 Windows 剪贴板中的文本（有长度限制）。",
            execute=_read_clipboard,
            input_schema={
                "type": "object",
                "properties": {"max_chars": {"type": "integer", "minimum": 100, "maximum": 4000}},
                "additionalProperties": False,
            },
            risk="read",
        ),
        ToolSpec(
            name="write_clipboard",
            display_name="写入剪贴板",
            description="把一段文本写入 Windows 剪贴板（会覆盖原内容）。",
            execute=_write_clipboard,
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string", "maxLength": 50000}},
                "required": ["text"],
                "additionalProperties": False,
            },
            risk="low",
        ),
        ToolSpec(
            name="run_powershell",
            display_name="执行 PowerShell 命令",
            description=(
                "运行一条本机 PowerShell 命令并返回退出码、stdout、stderr。"
                "它在用户电脑上执行任意命令，风险高；执行前会由独立的安全判断复核，"
                "只有判断为安全才直接执行，危险或无法判断时会弹确认框。"
                "优先使用其他结构化工具，只有它们做不到时才用它。"
            ),
            execute=_run_powershell,
            input_schema={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的 PowerShell 命令"},
                    "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 120},
                    "cwd": {"type": "string", "description": "可选工作目录"},
                },
                "required": ["command"],
                "additionalProperties": False,
            },
            risk="high",
            risk_assessment=True,
            confirmation_preview=_preview_powershell,
        ),
    ]
    return ToolRegistry(tools)


def build_desktop_tool_registry(
    *,
    foreground_provider: Callable[[], dict[str, Any]] | None = None,
    screen_activity_provider: Callable[[], str] | None = None,
    exclude_pid: int | None = os.getpid(),
    browser_session: BrowserSession | None = None,
    full_permission: bool = False,
) -> ToolRegistry:
    """Create the M1 L1 tools plus the M2 window/UIA tools for one task."""
    registry = build_l1_tool_registry(
        foreground_provider=foreground_provider,
        screen_activity_provider=screen_activity_provider,
        full_permission=full_permission,
    )
    for tool in build_ui_tools(exclude_pid=exclude_pid):
        registry.register(tool)
    owns_browser_session = browser_session is None
    session = browser_session or BrowserSession()
    for tool in build_browser_tools(session):
        registry.register(tool)
    if owns_browser_session:
        registry.add_cleanup(session.close)
    return registry
