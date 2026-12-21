"""M2 window and UI-Automation tools for the desktop agent.

Read-only window/control inspection does not change the desktop.  Every
state-changing UI action (focusing is the exception, since it only selects a
window) is an individually confirmed high-risk tool call.
"""
from __future__ import annotations

import collections
import ctypes
import json
import os
import time
from ctypes import wintypes
from typing import Any

import desktop_context
from desktop_agent import ToolSpec

DEFAULT_MAX_WINDOWS = 30
DEFAULT_MAX_CONTROLS = 60
_CONTROL_CACHE_LIMIT = 600
_UI_ACTION_VALUES = {
    "invoke",
    "click",
    "right_click",
    "double_click",
    "hover",
    "scroll_up",
    "scroll_down",
    "set_value",
    "toggle",
    "select",
    "expand",
    "collapse",
    "focus",
}


def _uia():
    # Imported lazily so the pet window/chat can still start if the optional
    # UI-automation dependency is missing or being upgraded.
    import uiautomation as auto

    return auto


def _clean(value: Any, limit: int = 160) -> str:
    return " ".join(str(value or "").split())[:limit]


def _int_arg(
    arguments: dict[str, Any], key: str, default: int, low: int, high: int
) -> int:
    try:
        value = int(arguments.get(key, default))
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def _user32():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [
        wintypes.HWND,
        wintypes.LPWSTR,
        ctypes.c_int,
    ]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetFocus.argtypes = [wintypes.HWND]
    user32.SetFocus.restype = wintypes.HWND
    user32.AttachThreadInput.argtypes = [
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.BOOL,
    ]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.GetForegroundWindow.restype = wintypes.HWND
    return user32


def _window_title(user32, hwnd: int) -> str:
    try:
        length = int(user32.GetWindowTextLengthW(hwnd))
    except Exception:
        return ""
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    try:
        user32.GetWindowTextW(hwnd, buffer, length + 1)
    except Exception:
        return ""
    return _clean(buffer.value, 240)


def _window_pid(user32, hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    try:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    except Exception:
        return 0
    return int(pid.value)


def _window_rect(user32, hwnd: int) -> dict[str, int] | None:
    rect = wintypes.RECT()
    try:
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
    except Exception:
        return None
    return {
        "left": int(rect.left),
        "top": int(rect.top),
        "right": int(rect.right),
        "bottom": int(rect.bottom),
        "width": int(rect.right - rect.left),
        "height": int(rect.bottom - rect.top),
    }


def _get_uia_window(auto, hwnd: int):
    try:
        control = auto.ControlFromHandle(int(hwnd))
    except Exception:
        return None
    return control


def _force_foreground(user32, hwnd: int) -> bool:
    """Try Win32 activation, including the AttachThreadInput fallback."""
    if int(user32.GetForegroundWindow() or 0) == hwnd:
        return True
    if user32.SetForegroundWindow(hwnd):
        if int(user32.GetForegroundWindow() or 0) == hwnd:
            return True
    foreground = int(user32.GetForegroundWindow() or 0)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    current_thread = int(kernel32.GetCurrentThreadId())
    foreground_pid = wintypes.DWORD(0)
    target_pid = wintypes.DWORD(0)
    foreground_thread = int(
        user32.GetWindowThreadProcessId(foreground, ctypes.byref(foreground_pid))
    )
    target_thread = int(
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(target_pid))
    )
    attached: list[int] = []
    try:
        for thread in {foreground_thread, target_thread}:
            if thread and thread != current_thread:
                if user32.AttachThreadInput(current_thread, thread, True):
                    attached.append(thread)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    finally:
        for thread in attached:
            user32.AttachThreadInput(current_thread, thread, False)
    time.sleep(0.15)
    return int(user32.GetForegroundWindow() or 0) == hwnd


def _pattern(control, getter: str):
    fn = getattr(control, getter, None)
    if not callable(fn):
        return None
    try:
        return fn()
    except Exception:
        return None


class _UiSession:
    """Per-task control cache so model-visible refs never need raw COM pointers."""

    def __init__(self, exclude_pid: int | None) -> None:
        self.exclude_pid = exclude_pid
        self._controls: "collections.OrderedDict[str, Any]" = collections.OrderedDict()
        self._labels: dict[str, str] = {}
        self._counter = 0

    def remember(self, control, label: str) -> str:
        self._counter += 1
        ref = f"ui{self._counter}"
        self._controls[ref] = control
        self._labels[ref] = _clean(label, 220)
        while len(self._controls) > _CONTROL_CACHE_LIMIT:
            old_ref, _ = self._controls.popitem(last=False)
            self._labels.pop(old_ref, None)
        return ref

    def get(self, ref: Any):
        return self._controls.get(str(ref or ""))

    def label(self, ref: Any) -> str:
        return self._labels.get(str(ref or ""), "")

    def clear(self) -> None:
        self._controls.clear()
        self._labels.clear()

    def list_windows(self, arguments: dict[str, Any]) -> dict[str, Any]:
        user32 = _user32()
        limit = _int_arg(arguments, "max_windows", DEFAULT_MAX_WINDOWS, 1, 50)
        foreground = int(user32.GetForegroundWindow() or 0)
        collected: list[dict[str, Any]] = []
        try:
            callback_type = ctypes.WINFUNCTYPE(
                wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
            )

            @callback_type
            def callback(hwnd, _lparam):
                hwnd = int(hwnd)
                try:
                    if not user32.IsWindowVisible(hwnd):
                        return True
                    title = _window_title(user32, hwnd)
                    if not title:
                        return True
                    pid = _window_pid(user32, hwnd)
                    if self.exclude_pid is not None and pid == self.exclude_pid:
                        return True
                    app = desktop_context.process_name_for_pid(pid)
                    minimized = bool(user32.IsIconic(hwnd))
                    rect = None if minimized else _window_rect(user32, hwnd)
                    if rect is not None and (rect["width"] <= 0 or rect["height"] <= 0):
                        return True
                    sensitive = bool(
                        desktop_context._is_sensitive_title(title)
                    )
                    collected.append(
                        {
                            "hwnd": hwnd,
                            "title": "[窗口标题已隐藏]" if sensitive else title,
                            "title_hidden": sensitive,
                            "app": app,
                            "app_name": desktop_context.app_display_name(app),
                            "pid": pid,
                            "active": hwnd == foreground,
                            "minimized": minimized,
                            "rect": rect,
                        }
                    )
                except Exception:
                    pass
                return True

            user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
            user32.EnumWindows.restype = wintypes.BOOL
            user32.EnumWindows(callback, 0)
        except Exception as exc:
            return {
                "ok": False,
                "error": "window_enumeration_failed",
                "detail": type(exc).__name__,
            }
        truncated = len(collected) > limit
        windows = collected[:limit]
        for index, item in enumerate(windows):
            item["order"] = index
        return {
            "ok": True,
            "windows": windows,
            "foreground_hwnd": foreground,
            "truncated": truncated,
            "count": len(windows),
        }

    def _window_for_action(self, hwnd: Any) -> tuple[Any | None, str, int, dict[str, Any] | None]:
        try:
            handle = int(hwnd)
        except (TypeError, ValueError):
            return None, "", 0, {"ok": False, "error": "invalid_hwnd"}
        user32 = _user32()
        if not handle or not user32.IsWindow(handle):
            return None, "", 0, {"ok": False, "error": "window_not_found"}
        title = _window_title(user32, handle)
        pid = _window_pid(user32, handle)
        if self.exclude_pid is not None and pid == self.exclude_pid:
            return None, "", pid, {"ok": False, "error": "own_window_not_allowed"}
        if title and desktop_context._is_sensitive_title(title):
            return None, "", pid, {"ok": False, "error": "blocked_sensitive_window"}
        auto = _uia()
        control = _get_uia_window(auto, handle)
        if control is None:
            return None, "", pid, {"ok": False, "error": "window_not_found"}
        return control, title, pid, None

    def focus_window(self, arguments: dict[str, Any]) -> dict[str, Any]:
        control, title, pid, error = self._window_for_action(arguments.get("hwnd"))
        if error is not None:
            return error
        hwnd = int(arguments.get("hwnd"))
        auto = _uia()
        user32 = _user32()
        try:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            if not _force_foreground(user32, hwnd):
                try:
                    auto.SwitchToThisWindow(hwnd)
                    time.sleep(0.15)
                except Exception:
                    pass
            foreground = int(user32.GetForegroundWindow() or 0)
            ok = foreground == hwnd
            result: dict[str, Any] = {
                "ok": ok,
                "hwnd": hwnd,
                "title": title,
                "foreground_hwnd": foreground,
            }
            if not ok:
                result["error"] = "focus_failed"
            return result
        except Exception as exc:
            return {
                "ok": False,
                "error": "focus_failed",
                "detail": f"{type(exc).__name__}: {str(exc)[:160]}",
            }

    def window_controls(self, arguments: dict[str, Any]) -> dict[str, Any]:
        control, title, _pid, error = self._window_for_action(arguments.get("hwnd"))
        if error is not None:
            return error
        max_nodes = _int_arg(
            arguments, "max_nodes", DEFAULT_MAX_CONTROLS, 1, 150
        )
        max_depth = _int_arg(arguments, "max_depth", 3, 0, 5)
        query = _clean(arguments.get("query"), 80).lower()
        queue: collections.deque = collections.deque([(control, 0)])
        scanned = 0
        truncated = False
        matches: list[dict[str, Any]] = []

        while queue:
            node, depth = queue.popleft()
            try:
                children = node.GetChildren()
            except Exception:
                children = []
            for child in children:
                if scanned >= max_nodes:
                    truncated = True
                    break
                scanned += 1
                if depth < max_depth:
                    queue.append((child, depth + 1))
                try:
                    if bool(child.IsOffscreen):
                        continue
                except Exception:
                    pass
                info = self._control_info(child)
                if info is None:
                    continue
                if query:
                    haystack = " ".join(
                        str(info.get(key) or "")
                        for key in ("name", "automation_id", "type", "class_name")
                    ).lower()
                    if query not in haystack:
                        continue
                info["ref"] = self.remember(child, self._label(info))
                matches.append(info)
            if truncated:
                break
        return {
            "ok": True,
            "hwnd": int(arguments.get("hwnd")),
            "window_title": title,
            "controls": matches,
            "count": len(matches),
            "scanned": scanned,
            "truncated": truncated,
        }

    @staticmethod
    def _label(info: dict[str, Any]) -> str:
        name = str(info.get("name") or "")
        kind = str(info.get("type") or "控件")
        return f"{kind}「{name[:80]}」" if name else kind

    @staticmethod
    def _control_info(control) -> dict[str, Any] | None:
        try:
            control_type = _clean(control.ControlTypeName, 40)
            name = _clean(control.Name, 240)
            automation_id = _clean(control.AutomationId, 160)
            class_name = _clean(control.ClassName, 100)
            enabled = bool(control.IsEnabled)
            focusable = bool(control.IsKeyboardFocusable)
        except Exception:
            return None
        actions: list[str] = []
        invoke = _pattern(control, "GetInvokePattern")
        if invoke is not None:
            actions.append("invoke")
        try:
            rect = control.BoundingRectangle
            if int(rect.right) - int(rect.left) > 0 and int(rect.bottom) - int(rect.top) > 0:
                actions.append("click")
                actions.extend(["right_click", "double_click", "hover"])
                rect_list = [
                    int(rect.left),
                    int(rect.top),
                    int(rect.right),
                    int(rect.bottom),
                ]
            else:
                rect_list = None
        except Exception:
            rect_list = None
        value = ""
        is_password = False
        try:
            is_password = bool(control.IsPassword)
        except Exception:
            pass
        value_pattern = _pattern(control, "GetValuePattern")
        if value_pattern is not None:
            actions.append("set_value")
            if not is_password:
                try:
                    raw_value = value_pattern.Value
                    if isinstance(raw_value, str):
                        raw_value = raw_value[:400]
                    value = _clean(raw_value, 200)
                except Exception:
                    value = ""
        toggle = _pattern(control, "GetTogglePattern")
        if toggle is not None:
            actions.append("toggle")
        select = _pattern(control, "GetSelectionItemPattern")
        if select is not None:
            actions.append("select")
        expand = _pattern(control, "GetExpandCollapsePattern")
        expand_state = ""
        if expand is not None:
            try:
                expand_state = str(expand.ExpandCollapseState)
            except Exception:
                expand_state = ""
            actions.append("expand")
            actions.append("collapse")
        if focusable:
            actions.append("focus")
        return {
            "type": control_type,
            "name": name,
            "automation_id": automation_id,
            "class_name": class_name,
            "enabled": enabled,
            "focusable": focusable,
            "rect": rect_list,
            "actions": actions,
            "expand_state": expand_state,
            "value": value,
            "is_password": is_password,
        }

    def _describe_control(self, ref: Any) -> str:
        control = self.get(ref)
        if control is None:
            return "控件引用无效或已过期"
        info = self._control_info(control)
        if info is None:
            return "控件已不可用"
        text = self._label(info)
        if info.get("automation_id"):
            text += f"，AutomationId={info['automation_id']}"
        if info.get("rect"):
            text += f"，区域={info['rect']}"
        return text

    def perform_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        ref = str(arguments.get("ref") or "")
        action = str(arguments.get("action") or "").strip().lower()
        if action not in _UI_ACTION_VALUES:
            return {"ok": False, "error": "unsupported_action", "action": action}
        if action == "set_value" and "value" not in arguments:
            return {"ok": False, "error": "missing_value"}
        control = self.get(ref)
        if control is None:
            return {"ok": False, "error": "invalid_control_ref"}
        try:
            if action == "invoke":
                pattern = _pattern(control, "GetInvokePattern")
                if pattern is None:
                    return {"ok": False, "error": "action_not_supported", "action": action}
                pattern.Invoke()
            elif action == "click":
                control.Click()
            elif action == "right_click":
                control.RightClick()
            elif action == "double_click":
                control.DoubleClick()
            elif action == "hover":
                control.MoveCursorToMyCenter()
            elif action in {"scroll_up", "scroll_down"}:
                count = _int_arg(arguments, "wheel_times", 3, 1, 20)
                if action == "scroll_up":
                    control.WheelUp(wheelTimes=count, waitTime=0.2)
                else:
                    control.WheelDown(wheelTimes=count, waitTime=0.2)
            elif action == "set_value":
                pattern = _pattern(control, "GetValuePattern")
                if pattern is None:
                    return {"ok": False, "error": "action_not_supported", "action": action}
                pattern.SetValue(str(arguments.get("value") or ""))
            elif action == "toggle":
                pattern = _pattern(control, "GetTogglePattern")
                if pattern is None:
                    return {"ok": False, "error": "action_not_supported", "action": action}
                pattern.Toggle()
            elif action == "select":
                pattern = _pattern(control, "GetSelectionItemPattern")
                if pattern is None:
                    return {"ok": False, "error": "action_not_supported", "action": action}
                pattern.Select()
            elif action == "expand":
                pattern = _pattern(control, "GetExpandCollapsePattern")
                if pattern is None:
                    return {"ok": False, "error": "action_not_supported", "action": action}
                pattern.Expand()
            elif action == "collapse":
                pattern = _pattern(control, "GetExpandCollapsePattern")
                if pattern is None:
                    return {"ok": False, "error": "action_not_supported", "action": action}
                pattern.Collapse()
            elif action == "focus":
                control.SetFocus()
            if action != "focus":
                time.sleep(0.25)
            return {
                "ok": True,
                "action": action,
                "ref": ref,
                "control": self._describe_control(ref),
            }
        except Exception as exc:
            return {
                "ok": False,
                "error": "action_failed",
                "action": action,
                "detail": f"{type(exc).__name__}: {str(exc)[:160]}",
            }

    def preview_action(self, arguments: dict[str, Any]) -> str:
        action = str(arguments.get("action") or "")
        label = self._describe_control(arguments.get("ref"))
        lines = [f"目标控件：{label}", f"动作：{action}"]
        if "value" in arguments:
            value = str(arguments.get("value") or "")
            lines.append("写入/输入：" + value[:600] + ("…" if len(value) > 600 else ""))
        if action in {"scroll_up", "scroll_down"}:
            lines.append(
                "滚动格数：" + str(_int_arg(arguments, "wheel_times", 3, 1, 20))
            )
        lines.append("只在本次任务中有效；确认后才会操作该控件。")
        return "\n".join(lines)


def _preview_keys(arguments: dict[str, Any]) -> str:
    return "向当前前台窗口发送按键：\n" + str(arguments.get("keys") or "")[:800]


def _preview_text(arguments: dict[str, Any]) -> str:
    text = str(arguments.get("text") or "")
    return "向当前前台窗口输入文本：\n" + text[:800] + ("…" if len(text) > 800 else "")


def _press_keys(arguments: dict[str, Any]) -> dict[str, Any]:
    keys = arguments.get("keys")
    if not isinstance(keys, str) or not keys:
        return {"ok": False, "error": "empty_keys"}
    if len(keys) > 2000:
        return {"ok": False, "error": "keys_too_long"}
    try:
        auto = _uia()
        auto.SendKeys(keys, interval=0.02, waitTime=0.3, charMode=True)
        return {"ok": True, "sent_chars": len(keys)}
    except Exception as exc:
        return {
            "ok": False,
            "error": "send_keys_failed",
            "detail": f"{type(exc).__name__}: {str(exc)[:160]}",
        }


def _type_text(arguments: dict[str, Any]) -> dict[str, Any]:
    text = arguments.get("text")
    if not isinstance(text, str) or not text:
        return {"ok": False, "error": "empty_text"}
    if len(text) > 2000:
        return {"ok": False, "error": "text_too_long", "max_chars": 2000}
    try:
        auto = _uia()
        for char in text:
            if char == "\n":
                auto.SendKey(auto.Keys.VK_RETURN, waitTime=0.03)
            elif char == "\t":
                auto.SendKey(auto.Keys.VK_TAB, waitTime=0.03)
            elif char == "\r":
                continue
            else:
                auto.SendUnicodeChar(char, True)
                time.sleep(0.002)
        time.sleep(0.15)
        return {"ok": True, "chars": len(text)}
    except Exception as exc:
        return {
            "ok": False,
            "error": "type_failed",
            "detail": f"{type(exc).__name__}: {str(exc)[:160]}",
        }


def _wait(arguments: dict[str, Any]) -> dict[str, Any]:
    try:
        seconds = float(arguments.get("seconds", 1.0))
    except (TypeError, ValueError):
        return {"ok": False, "error": "invalid_wait_seconds"}
    if not 0.1 <= seconds <= 30.0:
        return {"ok": False, "error": "invalid_wait_seconds"}
    time.sleep(seconds)
    return {"ok": True, "waited_seconds": seconds}


def build_ui_tools(*, exclude_pid: int | None = os.getpid()) -> list[ToolSpec]:
    session = _UiSession(exclude_pid)

    def list_windows(arguments: dict[str, Any]) -> dict[str, Any]:
        return session.list_windows(arguments)

    def focus_window(arguments: dict[str, Any]) -> dict[str, Any]:
        return session.focus_window(arguments)

    def window_controls(arguments: dict[str, Any]) -> dict[str, Any]:
        return session.window_controls(arguments)

    def perform_action(arguments: dict[str, Any]) -> dict[str, Any]:
        return session.perform_action(arguments)

    def preview_action(arguments: dict[str, Any]) -> str:
        return session.preview_action(arguments)

    return [
        ToolSpec(
            name="wait",
            display_name="等待界面响应",
            description=(
                "只等待指定秒数，让应用完成加载、动画或窗口切换，不进行任何操作。"
                "范围 0.1–30 秒；等待期间不能中途停止，建议先用 1–2 秒再检查。"
            ),
            execute=_wait,
            input_schema={
                "type": "object",
                "properties": {
                    "seconds": {"type": "number", "minimum": 0.1, "maximum": 30}
                },
                "required": ["seconds"],
                "additionalProperties": False,
            },
            risk="read",
        ),
        ToolSpec(
            name="list_windows",
            display_name="查看打开的窗口",
            description=(
                "只读列出当前 Windows 桌面上可见的顶层窗口（标题、应用、HWND、"
                "是否前台/最小化、位置）。要操作某个窗口时，先用这里返回的 hwnd。"
                "不包含 Amadeus 自己的窗口。"
            ),
            execute=list_windows,
            input_schema={
                "type": "object",
                "properties": {
                    "max_windows": {"type": "integer", "minimum": 1, "maximum": 50}
                },
                "additionalProperties": False,
            },
        ),
        ToolSpec(
            name="focus_window",
            display_name="聚焦窗口",
            description=(
                "把指定的窗口带到前台（必要时从最小化恢复）。只接受 list_windows "
                "返回的 hwnd。会改变当前前台窗口，但不会点击或输入。"
            ),
            execute=focus_window,
            input_schema={
                "type": "object",
                "properties": {"hwnd": {"type": "integer"}},
                "required": ["hwnd"],
                "additionalProperties": False,
            },
            risk="low",
        ),
        ToolSpec(
            name="get_window_controls",
            display_name="查看窗口的界面控件",
            description=(
                "只读读取指定窗口的 UIA 界面控件（按钮、输入框、列表项等）。"
                "返回的 ref 可用于 perform_ui_action。可按 query 按名称/类型筛选。"
                "控件树可能很大：先用较小的 max_nodes 或 query；列表可能被截断。"
            ),
            execute=window_controls,
            input_schema={
                "type": "object",
                "properties": {
                    "hwnd": {"type": "integer"},
                    "max_depth": {"type": "integer", "minimum": 0, "maximum": 5},
                    "max_nodes": {"type": "integer", "minimum": 1, "maximum": 150},
                    "query": {"type": "string", "description": "可选的名称/类型/ID 筛选词"},
                },
                "required": ["hwnd"],
                "additionalProperties": False,
            },
            risk="read",
        ),
        ToolSpec(
            name="perform_ui_action",
            display_name="操作界面控件",
            description=(
                "对 get_window_controls 返回的 ref 执行一个 UIA 控件动作："
                "invoke / click / right_click / double_click / hover / "
                "scroll_up / scroll_down / set_value / toggle / select / "
                "expand / collapse / focus。"
                "set_value 需要同时在 value 中给出文本。执行前由独立的安全判断复核，"
                "危险或无法判断时会要求用户确认；"
                "滚动动作用 wheel_times 指定滚轮格数（1–20，默认 3）。"
                "优先用所选控件 actions 中列出的能力。"
            ),
            execute=perform_action,
            input_schema={
                "type": "object",
                "properties": {
                    "ref": {"type": "string"},
                    "action": {
                        "type": "string",
                        "enum": sorted(_UI_ACTION_VALUES),
                    },
                    "value": {"type": "string"},
                    "wheel_times": {"type": "integer", "minimum": 1, "maximum": 20},
                },
                "required": ["ref", "action"],
                "additionalProperties": False,
            },
            risk="high",
            risk_assessment=True,
            confirmation_preview=preview_action,
        ),
        ToolSpec(
            name="press_keys",
            display_name="发送按键",
            description=(
                "向当前前台窗口发送键盘按键/组合键。使用 UIAutomation 的 SendKeys "
                "语法：普通文字直接写，组合键写 {Ctrl}l、{Ctrl}c、{Alt}{F4}、{Enter}、"
                "{Esc}、{Tab}、{Shift} 等。执行前由独立的安全判断复核，"
                "危险或无法判断时会要求用户确认。"
            ),
            execute=_press_keys,
            input_schema={
                "type": "object",
                "properties": {"keys": {"type": "string"}},
                "required": ["keys"],
                "additionalProperties": False,
            },
            risk="high",
            risk_assessment=True,
            confirmation_preview=_preview_keys,
        ),
        ToolSpec(
            name="type_text",
            display_name="输入文本",
            description=(
                "把文本逐字符输入到当前前台窗口的焦点控件（支持中文/换行）；"
                "需要先 focus_window / perform_ui_action。执行前由独立的安全判断复核，"
                "危险或无法判断时会要求用户确认。"
                "最多 2000 字符。标准输入框优先用 perform_ui_action 的 set_value。"
            ),
            execute=_type_text,
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            risk="high",
            risk_assessment=True,
            confirmation_preview=_preview_text,
        ),
    ]
