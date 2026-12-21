"""Read-only Feishu message lookup through the bundled ``lark-cli``.

Feishu IM realtime event keys in the bundled CLI only accept bot identity, so
this user-identity reader is intentionally a *polling* interface: callers pass
a time window to the two available selectors (``@我`` in groups, or private
chats).  It never sends messages, changes read state, or downloads resources.

The binary ships in ``work_agent/bin`` and runs with its own USERPROFILE
(``runtime/lark-cli-home``), so it never reads DSH's CLI config or login state.
The CLI owns its login state/tokens — this module never reads or prints them.
``AMADEUS_LARK_CLI`` and ``AMADEUS_LARK_HOME`` are test/development overrides.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

SearchKind = Literal["at_me", "p2p"]
DEFAULT_WORK_PROFILE = "amadeus-work"


class LarkCliError(RuntimeError):
    """lark-cli is unavailable, unauthenticated, or returned an error."""


@dataclass(frozen=True)
class FeishuMessage:
    """Normalized subset of one message returned by ``im +messages-search``."""

    message_id: str
    source: SearchKind
    chat_id: str
    chat_type: str
    chat_label: str
    sender_id: str
    sender_name: str
    msg_type: str
    content: str
    create_time: str
    mentions: tuple[dict[str, str], ...] = ()
    deleted: bool = False
    updated: bool = False
    is_mention: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def find_lark_cli() -> Path:
    """Return the bundled lark-cli path, preferring an explicit override."""
    override = os.environ.get("AMADEUS_LARK_CLI", "").strip()
    if override:
        path = Path(override)
        if path.is_file():
            return path
    bundled = Path(__file__).resolve().parent / "bin" / "lark-cli.exe"
    if bundled.is_file():
        return bundled
    raise LarkCliError(
        f"bundled lark-cli not found at {bundled}. Reinstall the app or set "
        "AMADEUS_LARK_CLI to a lark-cli executable."
    )


def lark_home() -> Path:
    """App-owned home for lark-cli config, key references and OAuth tokens."""
    override = os.environ.get("AMADEUS_LARK_HOME", "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[1] / "runtime" / "lark-cli-home"


def lark_env() -> dict[str, str]:
    """Environment that keeps lark-cli away from DSH's ~/.lark-cli state."""
    env = os.environ.copy()
    env["LARKSUITE_CLI_NO_UPDATE_NOTIFIER"] = "1"
    env["LARKSUITE_CLI_NO_SKILLS_NOTIFIER"] = "1"
    home = str(lark_home())
    env["USERPROFILE"] = home
    env["HOME"] = home
    return env


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def _json_object(text: str) -> dict[str, Any] | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            value = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
    return value if isinstance(value, dict) else None


def _error_detail(text: str) -> str:
    data = _json_object(text)
    if not data:
        return (text or "").strip()[:500]
    error = data.get("error") if isinstance(data.get("error"), dict) else {}
    detail = str(error.get("message") or data.get("message") or "")
    hint = str(error.get("hint") or "")
    if hint:
        detail = f"{detail} ({hint})" if detail else hint
    return detail[:700] or "unknown lark-cli error"


def _run_json(
    args: list[str],
    *,
    timeout: float = 90.0,
    profile: str = DEFAULT_WORK_PROFILE,
) -> dict[str, Any]:
    cli = find_lark_cli()
    env = lark_env()
    try:
        proc = subprocess.run(
            [str(cli), "--profile", profile, *args],
            capture_output=True,
            timeout=timeout,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise LarkCliError(f"lark-cli timed out after {timeout:g}s") from exc
    except OSError as exc:
        raise LarkCliError(f"could not start lark-cli: {exc}") from exc

    stdout = _decode(proc.stdout)
    stderr = _decode(proc.stderr)
    if proc.returncode != 0:
        detail = _error_detail(stderr) or _error_detail(stdout)
        raise LarkCliError(f"lark-cli exit {proc.returncode}: {detail}")
    data = _json_object(stdout)
    if data is None:
        raise LarkCliError("lark-cli returned non-JSON output")
    if data.get("ok") is False:
        raise LarkCliError(_error_detail(stdout))
    return data


def _normalize(item: dict[str, Any], kind: SearchKind) -> FeishuMessage:
    sender = item.get("sender") if isinstance(item.get("sender"), dict) else {}
    raw_mentions = item.get("mentions") if isinstance(item.get("mentions"), list) else []
    mentions: list[dict[str, str]] = []
    for mention in raw_mentions:
        if not isinstance(mention, dict):
            continue
        mentions.append(
            {
                "id": str(mention.get("id") or ""),
                "name": str(mention.get("name") or ""),
            }
        )
    chat_type = str(item.get("chat_type") or "")
    chat_name = str(item.get("chat_name") or "").strip()
    if chat_name:
        chat_label = chat_name
    elif chat_type == "p2p":
        chat_label = "私聊"
    else:
        chat_label = str(item.get("chat_id") or "未知会话")
    return FeishuMessage(
        message_id=str(item.get("message_id") or ""),
        source=kind,
        chat_id=str(item.get("chat_id") or ""),
        chat_type=chat_type,
        chat_label=chat_label,
        sender_id=str(sender.get("id") or ""),
        sender_name=str(sender.get("name") or ""),
        msg_type=str(item.get("msg_type") or ""),
        content=str(item.get("content") or ""),
        create_time=str(item.get("create_time") or ""),
        mentions=tuple(mentions),
        deleted=bool(item.get("deleted")),
        updated=bool(item.get("updated")),
        is_mention=(kind == "at_me"),
    )


def search_messages(
    kind: SearchKind,
    *,
    start: str,
    end: str,
    page_size: int = 50,
    page_limit: int = 10,
    timeout: float = 90.0,
    profile: str = DEFAULT_WORK_PROFILE,
) -> list[FeishuMessage]:
    """Read messages in one user-visible selector and a local-time window.

    ``kind='at_me'`` uses Feishu's user-scoped ``--is-at-me`` filter (group
    mentions); ``kind='p2p'`` uses ``--chat-type=p2p`` to cover direct chats.
    No messages are modified.
    """
    if kind not in ("at_me", "p2p"):
        raise ValueError(f"unsupported search kind: {kind!r}")
    if not start or not end:
        raise ValueError("start and end must be ISO-8601 strings with offset")
    args = [
        "im",
        "+messages-search",
        "--as",
        "user",
        "--query",
        "",
        "--start",
        start,
        "--end",
        end,
        "--page-size",
        str(max(1, min(50, int(page_size)))),
        "--page-all",
        "--page-limit",
        str(max(1, int(page_limit))),
        "--format",
        "json",
        "--no-reactions",
    ]
    if kind == "at_me":
        args.append("--is-at-me")
    else:
        # The CLI requires --flag=value form for this enum in subprocess argv.
        args.append("--chat-type=p2p")
    data = _run_json(args, timeout=timeout, profile=profile)
    inner = data.get("data")
    if not isinstance(inner, dict) or not isinstance(inner.get("messages"), list):
        raise LarkCliError("lark-cli search response has no data.messages list")
    result: list[FeishuMessage] = []
    seen_ids: set[str] = set()
    for item in inner["messages"]:
        if not isinstance(item, dict):
            continue
        message = _normalize(item, kind)
        if not message.message_id or message.message_id in seen_ids:
            continue
        seen_ids.add(message.message_id)
        result.append(message)
    result.sort(key=lambda message: (message.create_time, message.message_id))
    return result


def search_at_me(*, start: str, end: str, **kwargs: Any) -> list[FeishuMessage]:
    return search_messages("at_me", start=start, end=end, **kwargs)


def search_p2p(*, start: str, end: str, **kwargs: Any) -> list[FeishuMessage]:
    return search_messages("p2p", start=start, end=end, **kwargs)
