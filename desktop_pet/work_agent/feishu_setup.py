"""App-owned Feishu connection settings for the desktop pet.

The pet ships its own ``lark-cli.exe`` and gives every invocation an isolated
USERPROFILE (``desktop_pet/runtime/lark-cli-home``).  The user enters App ID and
App Secret in the pet's settings panel; the secret goes to lark-cli through
stdin and is stored by its keychain, never in the pet's config or logs.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

from .feishu_lark import (
    DEFAULT_WORK_PROFILE,
    _decode,
    _error_detail,
    find_lark_cli,
    lark_env,
    lark_home,
)

# Enough for the read-only @me/p2p message search.  The existing DSH-created
# app already has these; a newly created app should enable them in the console.
WORK_SCOPES: tuple[str, ...] = (
    "search:message",
    "im:message:readonly",
    "im:chat:read",
    "im:message.group_msg:get_as_user",
    "im:message.p2p_msg:get_as_user",
    # Automatic digests for Feishu doc/wiki links found in polled messages.
    "docs:document.content:read",
    "docs:document.comment:read",
    "docx:document:readonly",
    "wiki:node:read",
    "wiki:node:retrieve",
    # Read-only Feishu Tasks for the startup unfinished-task card.
    "task:task:read",
)


class FeishuSetupError(RuntimeError):
    """The standalone lark-cli app connection could not be read or changed."""


def _run_cli(
    args: list[str],
    *,
    input_text: str | None = None,
    timeout: float = 60.0,
    use_profile: bool = True,
) -> tuple[int, str, str]:
    cli = find_lark_cli()
    profile_args = ["--profile", DEFAULT_WORK_PROFILE] if use_profile else []
    env = lark_env()
    try:
        proc = subprocess.run(
            [str(cli), *profile_args, *args],
            input=input_text.encode("utf-8") if input_text is not None else None,
            capture_output=True,
            timeout=timeout,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise FeishuSetupError(f"lark-cli timed out after {timeout:g}s") from exc
    except OSError as exc:
        raise FeishuSetupError(f"could not start bundled lark-cli: {exc}") from exc
    return proc.returncode, _decode(proc.stdout), _decode(proc.stderr)


def _json_or_none(text: str) -> Any:
    value = (text or "").strip()
    if not value:
        return None
    try:
        return json.loads(value)
    except ValueError:
        start = min(
            (pos for pos in (value.find("{"), value.find("[")) if pos >= 0),
            default=-1,
        )
        end = max(value.rfind("}"), value.rfind("]"))
        if start >= 0 and end > start:
            try:
                return json.loads(value[start : end + 1])
            except ValueError:
                return None
        return None


def _error_from_output(rc: int, stdout: str, stderr: str) -> str:
    detail = _error_detail(stderr)
    if detail == "unknown lark-cli error":
        detail = _error_detail(stdout)
    return f"lark-cli exit {rc}: {detail}"


def _profile_names() -> set[str]:
    rc, out, err = _run_cli(["profile", "list"], use_profile=False, timeout=30.0)
    if rc != 0:
        detail = _error_from_output(rc, out, err)
        if "no apps" in detail or "invalid config format" in detail:
            return set()
        raise FeishuSetupError(detail)
    data = _json_or_none(out)
    if not isinstance(data, list):
        raise FeishuSetupError("lark-cli profile list returned non-JSON output")
    return {
        str(item.get("name"))
        for item in data
        if isinstance(item, dict) and item.get("name")
    }


def get_work_connection_status() -> dict[str, Any]:
    """Return the standalone app's configuration + user-token status."""
    base: dict[str, Any] = {
        "configured": False,
        "app_id": "",
        "brand": "",
        "authorized": False,
        "token_status": "",
        "user_name": "",
        "user_open_id": "",
        "message": "",
    }
    if DEFAULT_WORK_PROFILE not in _profile_names():
        return base
    rc, out, err = _run_cli(["whoami", "--json"], timeout=30.0)
    data = _json_or_none(out)
    if rc != 0 or not isinstance(data, dict):
        return {**base, "configured": True, "message": _error_from_output(rc, out, err)[:220]}
    on_behalf = data.get("onBehalfOf") if isinstance(data.get("onBehalfOf"), dict) else {}
    token_status = str(data.get("tokenStatus") or "")
    identity = str(data.get("identity") or "")
    return {
        "configured": True,
        "app_id": str(data.get("appId") or ""),
        "brand": str(data.get("brand") or ""),
        "authorized": (
            identity == "user"
            and bool(data.get("available"))
            and token_status in ("ready", "valid")
        ),
        "token_status": token_status,
        "user_name": str(on_behalf.get("userName") or ""),
        "user_open_id": str(on_behalf.get("openId") or ""),
        "message": str(data.get("message") or ""),
    }


def remove_work_profile() -> bool:
    """Remove only the pet's independent profile; DSH's profiles stay intact."""
    names = _profile_names()
    if DEFAULT_WORK_PROFILE not in names:
        return False
    if names == {DEFAULT_WORK_PROFILE}:
        # lark-cli refuses to remove the only profile.  This home belongs to
        # the pet, so clear all config there and delete the leftover empty
        # config file (lark-cli cannot reload a zero-apps file).
        rc, out, err = _run_cli(["config", "remove"], use_profile=False, timeout=30.0)
        if rc != 0:
            raise FeishuSetupError(_error_from_output(rc, out, err))
        try:
            shutil.rmtree(lark_home() / ".lark-cli", ignore_errors=False)
        except OSError as exc:
            raise FeishuSetupError(f"cannot delete app-owned lark-cli config: {exc}") from exc
        return True
    rc, out, err = _run_cli(
        ["profile", "remove", DEFAULT_WORK_PROFILE],
        use_profile=False,
        timeout=30.0,
    )
    if rc != 0:
        raise FeishuSetupError(_error_from_output(rc, out, err))
    return True


def save_work_profile(app_id: str, app_secret: str, brand: str = "feishu") -> dict[str, Any]:
    """Create/replace the app-owned profile and return its connection status."""
    app_id = str(app_id or "").strip()
    app_secret = str(app_secret or "").strip()
    brand = str(brand or "feishu").strip().lower()
    if not app_id:
        raise FeishuSetupError("App ID 不能为空")
    if not app_secret:
        raise FeishuSetupError("App Secret 不能为空")
    if brand not in ("feishu", "lark"):
        raise FeishuSetupError("品牌只能是 feishu 或 lark")
    try:
        lark_home().mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise FeishuSetupError(f"cannot create app-owned lark-cli home: {exc}") from exc
    # Replacing only our own profile is intentional: it lets the panel refresh
    # a stale set of credentials without touching DSH's profile.
    remove_work_profile()
    rc, out, err = _run_cli(
        [
            "profile",
            "add",
            "--name",
            DEFAULT_WORK_PROFILE,
            "--app-id",
            app_id,
            "--app-secret-stdin",
            "--brand",
            brand,
        ],
        input_text=app_secret,
        use_profile=False,
        timeout=45.0,
    )
    if rc != 0:
        message = _error_from_output(rc, out, err).replace(app_secret, "***")
        raise FeishuSetupError(message[:700])
    return get_work_connection_status()


def _find_field(payload: Any, keys: tuple[str, ...]) -> str:
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        for value in payload.values():
            found = _find_field(value, keys)
            if found:
                return found
    elif isinstance(payload, list):
        for value in payload:
            found = _find_field(value, keys)
            if found:
                return found
    return ""


def start_work_auth() -> dict[str, Any]:
    """Start lark-cli device-flow login for the app-owned profile (nonblocking)."""
    rc, out, err = _run_cli(
        [
            "auth",
            "login",
            "--scope",
            " ".join(WORK_SCOPES),
            "--no-wait",
            "--json",
        ],
        timeout=40.0,
    )
    data = _json_or_none(out)
    if rc != 0 or not isinstance(data, (dict, list)):
        raise FeishuSetupError(_error_from_output(rc, out, err)[:700])
    url = _find_field(
        data,
        ("verification_url", "verification_uri_complete", "verification_uri"),
    )
    device_code = _find_field(data, ("device_code", "deviceCode"))
    if not url or not device_code:
        raise FeishuSetupError("lark-cli did not return a verification URL/device code")
    return {"verification_url": url, "device_code": device_code}


def complete_work_auth(device_code: str, timeout: float = 600.0) -> dict[str, Any]:
    """Poll an already-started device flow until the user completes it."""
    device_code = str(device_code or "").strip()
    if not device_code:
        raise FeishuSetupError("device code 不能为空")
    rc, out, err = _run_cli(
        ["auth", "login", "--device-code", device_code, "--json"],
        timeout=timeout,
    )
    data = _json_or_none(out)
    if rc != 0 or not isinstance(data, (dict, list)):
        raise FeishuSetupError(_error_from_output(rc, out, err)[:700])
    return data if isinstance(data, dict) else {"data": data}


def auth_warning(payload: dict[str, Any]) -> str:
    """Warn when the token flow succeeded but did not issue a refresh token."""
    def find_issued(value: Any) -> bool | None:
        if isinstance(value, dict):
            issued = value.get("refresh_token_issued")
            if isinstance(issued, bool):
                return issued
            for child in value.values():
                found = find_issued(child)
                if found is not None:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = find_issued(child)
                if found is not None:
                    return found
        return None

    if find_issued(payload) is False:
        return (
            "授权成功，但没有取得 refresh_token；用户 token 可能约 2 小时后失效，"
            "到期后需要在开发者后台开启可刷新用户凭证并重新授权。"
        )
    return ""
