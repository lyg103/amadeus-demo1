"""Read-only desktop activity context for normal chat.

This module observes the current foreground window and asks Windows' Global
System Media Transport Controls (GSMTC) for now-playing metadata.  It never
sends keyboard or mouse input, never changes window state, never records
keystrokes, and never captures audio.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_APP_DISPLAY_NAMES = {
    "code.exe": "Visual Studio Code",
    "foobar2000.exe": "foobar2000（本地音乐播放器）",
    "cloudmusic.exe": "网易云音乐",
    "cloudmusic2.exe": "网易云音乐",
    "qqmusic.exe": "QQ音乐",
    "kugou.exe": "酷狗音乐",
    "kwmusic.exe": "酷我音乐",
    "spotify.exe": "Spotify",
    "itunes.exe": "iTunes",
    "musicbee.exe": "MusicBee",
    "aimp.exe": "AIMP",
    "vlc.exe": "VLC",
    "potplayermini.exe": "PotPlayer",
    "potplayermini64.exe": "PotPlayer",
    "bilibili.exe": "哔哩哔哩",
    "applemusic.exe": "Apple Music",
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Mozilla Firefox",
    "explorer.exe": "文件资源管理器",
    "wechat.exe": "微信",
    "weixin.exe": "微信",
    "windowsterminal.exe": "Windows Terminal",
    "powershell.exe": "PowerShell",
    "pwsh.exe": "PowerShell",
    "notepad.exe": "记事本",
    "notepad++.exe": "Notepad++",
    "sublime_text.exe": "Sublime Text",
    "pycharm64.exe": "PyCharm",
    "idea64.exe": "IntelliJ IDEA",
    "discord.exe": "Discord",
    "telegram.exe": "Telegram",
    "steam.exe": "Steam",
    "obs64.exe": "OBS Studio",
    "photoshop.exe": "Adobe Photoshop",
    "winword.exe": "Microsoft Word",
    "excel.exe": "Microsoft Excel",
    "powerpnt.exe": "Microsoft PowerPoint",
    "wps.exe": "WPS Office",
}


def app_display_name(app: Any) -> str:
    """Return a friendly name while keeping the raw process executable."""
    raw = _clean_activity_text(app, 160)
    if not raw:
        return ""
    key = Path(raw).name.lower()
    return _APP_DISPLAY_NAMES.get(key, raw[:-4] if key.endswith(".exe") else raw)


# Windows PowerShell 5.1 exposes the WinRT projection needed by GSMTC.  The
# script stays ASCII-only and returns one compact JSON object on stdout.
_NOW_PLAYING_SCRIPT = r'''
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$sessions = @()
$windows = @()
$mediaError = ''
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
  function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
  }
  [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime] | Out-Null
  $manager = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
  $current = $manager.GetCurrentSession()
  $rawSessions = @($manager.GetSessions())
  foreach ($session in $rawSessions) {
    try {
      $props = Await ($session.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
      $playback = $session.GetPlaybackInfo()
      $timeline = $session.GetTimelineProperties()
      $start = [double]$timeline.StartTime.TotalSeconds
      $duration = [math]::Max(0.0, [double]$timeline.EndTime.TotalSeconds - $start)
      $position = [math]::Max(0.0, [double]$timeline.Position.TotalSeconds - $start)
      $sessions += [ordered]@{
        app = [string]$session.SourceAppUserModelId
        title = [string]$props.Title
        artist = [string]$props.Artist
        album = [string]$props.AlbumTitle
        status = $playback.PlaybackStatus.ToString().ToLowerInvariant()
        position_seconds = [math]::Round($position, 1)
        duration_seconds = [math]::Round($duration, 1)
        is_current = [object]::ReferenceEquals($session, $current)
      }
    } catch {}
  }
} catch {
  $mediaError = 'media_session_unavailable'
}
try {
  $playerNames = @('foobar2000','cloudmusic','cloudmusic2','qqmusic','kugou','kwmusic','spotify','itunes','musicbee','aimp','vlc','potplayermini','potplayermini64','bilibili','applemusic')
  foreach ($name in $playerNames) {
    Get-Process -Name $name -ErrorAction SilentlyContinue | ForEach-Object {
      $title = $_.MainWindowTitle
      if ($title) {
        $windows += [ordered]@{ app = ($_.ProcessName + '.exe'); title = [string]$title }
      }
    }
  }
} catch {}
[ordered]@{ sessions = @($sessions); windows = @($windows); error = $mediaError } | ConvertTo-Json -Depth 5 -Compress
'''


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


def process_name_for_pid(pid: int) -> str:
    """Return the executable basename for ``pid`` without gaining privileges."""
    if os.name != "nt" or pid <= 0:
        return ""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(
            _PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid)
        )
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(32768)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not kernel32.QueryFullProcessImageNameW(
                handle, 0, buffer, ctypes.byref(size)
            ):
                return ""
            return Path(buffer.value).name
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return ""


def _is_sensitive_title(title: str) -> bool:
    # Import lazily to avoid desktop_context <-> screen_awareness import cycle.
    try:
        from screen_awareness import is_sensitive_window_title

        return bool(title and is_sensitive_window_title(title))
    except Exception:
        return False


def _clean_activity_text(value: Any, limit: int = 200) -> str:
    text = " ".join(str(value or "").split()).strip()
    return text[:limit]


def foreground_activity() -> dict[str, Any]:
    """Read the current foreground window (best effort, no side effects)."""
    if os.name != "nt":
        return {"available": False, "reason": "windows_only"}
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.restype = wintypes.HWND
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
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return {"available": False, "reason": "no_foreground_window"}
        length = int(user32.GetWindowTextLengthW(hwnd))
        title = ""
        if length > 0:
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            title = buffer.value
        pid_value = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_value))
        pid = int(pid_value.value)
        app = process_name_for_pid(pid)
        sensitive = _is_sensitive_title(title)
        return {
            "available": True,
            "pid": pid,
            "app": _clean_activity_text(app, 160),
            "app_name": app_display_name(app),
            "title": "" if sensitive else _clean_activity_text(title),
            "title_hidden": sensitive,
        }
    except Exception:
        return {"available": False, "reason": "foreground_unavailable"}


def _format_foreground_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(snapshot, dict) or not snapshot:
        return {"available": False, "reason": "no_recent_non_pet_window"}
    title = snapshot.get("title")
    title_text = _clean_activity_text(title)
    hidden = bool(snapshot.get("sensitive_title")) or _is_sensitive_title(title_text)
    result: dict[str, Any] = {
        "available": True,
        "app": _clean_activity_text(snapshot.get("app"), 160),
        "app_name": app_display_name(snapshot.get("app")),
        "title": "" if hidden else title_text,
        "title_hidden": hidden,
    }
    seen_at = snapshot.get("at")
    if isinstance(seen_at, (int, float)) and seen_at > 0:
        result["age_seconds"] = max(0.0, round(time.time() - float(seen_at), 1))
    if snapshot.get("pid"):
        result["pid"] = int(snapshot["pid"])
    return result


def _media_seconds(value: Any) -> float:
    try:
        return round(max(0.0, float(value or 0)), 1)
    except (TypeError, ValueError):
        return 0.0


def _normalize_gsmtc_session(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    app = _clean_activity_text(item.get("app"), 200)
    title = _clean_activity_text(item.get("title"), 240)
    if not app and not title:
        return None
    return {
        "source": "gsmtc",
        "app": app,
        "app_name": app_display_name(app),
        "title": title,
        "artist": _clean_activity_text(item.get("artist"), 160),
        "album": _clean_activity_text(item.get("album"), 160),
        "status": _clean_activity_text(item.get("status"), 40).lower() or "unknown",
        "position_seconds": _media_seconds(item.get("position_seconds")),
        "duration_seconds": _media_seconds(item.get("duration_seconds")),
        "is_current": bool(item.get("is_current")),
    }


def _normalize_player_window(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    app = _clean_activity_text(item.get("app"), 200)
    title = _clean_activity_text(item.get("title"), 240)
    if not title:
        return None
    return {
        "source": "window_title",
        "app": app,
        "app_name": app_display_name(app),
        "title": title,
        "artist": "",
        "album": "",
        "status": "unknown",
        "position_seconds": 0.0,
        "duration_seconds": 0.0,
        "note": "该播放器没有暴露 Windows 媒体会话；这是播放器窗口标题，无法确认播放或暂停。",
    }


def read_now_playing(timeout_seconds: float = 8.0) -> dict[str, Any]:
    """Read all GSMTC sessions and known-player window titles (read-only)."""
    executable = _powershell_executable()
    if executable is None:
        return {"available": False, "reason": "windows_only", "sessions": [], "player_windows": []}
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
                _NOW_PLAYING_SCRIPT,
            ],
            capture_output=True,
            timeout=timeout_seconds,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {"available": False, "reason": "media_query_timeout", "sessions": [], "player_windows": []}
    except OSError:
        return {"available": False, "reason": "media_query_unavailable", "sessions": [], "player_windows": []}
    parsed = _json_object(proc.stdout)
    if parsed is None:
        return {"available": False, "reason": "media_query_unreadable", "sessions": [], "player_windows": []}

    def as_list(value: Any) -> list[Any]:
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            return [value]
        return []

    sessions = [
        session
        for session in (
            _normalize_gsmtc_session(item) for item in as_list(parsed.get("sessions"))
        )
        if session is not None
    ]
    player_windows: list[dict[str, Any]] = []
    seen_windows: set[tuple[str, str]] = set()
    for item in as_list(parsed.get("windows")):
        window = _normalize_player_window(item)
        if window is None:
            continue
        key = (window["app"].lower(), window["title"])
        if key in seen_windows:
            continue
        seen_windows.add(key)
        player_windows.append(window)
    sessions = sessions[:8]
    player_windows = player_windows[:8]
    media_error = _clean_activity_text(parsed.get("error"), 80)

    playing = [session for session in sessions if session["status"] == "playing"]
    if playing:
        selected = next((session for session in playing if session["is_current"]), playing[0])
        selection = "playing_session"
    elif player_windows:
        selected = dict(player_windows[0])
        selection = "window_title_fallback"
    elif sessions:
        selected = next((session for session in sessions if session["is_current"]), sessions[0])
        selection = "current_media_session"
    else:
        reason = media_error or "no_active_media_session"
        return {
            "available": False,
            "reason": reason,
            "sessions": [],
            "player_windows": [],
            "session_count": 0,
        }

    result = dict(selected)
    result.update(
        {
            "available": True,
            "selection": selection,
            "session_count": len(sessions),
            "sessions": sessions,
            "player_windows": player_windows,
        }
    )
    if media_error:
        result["session_error"] = media_error
    return result


def read_activity_context(
    foreground_provider: Callable[[], dict[str, Any]] | None = None,
    ambient_context: str = "",
) -> dict[str, Any]:
    """Return a compact read-only view of foreground activity and media."""
    snapshot: dict[str, Any] | None = None
    if callable(foreground_provider):
        try:
            candidate = foreground_provider()
            if isinstance(candidate, dict):
                snapshot = candidate
        except Exception:
            snapshot = None
    foreground = (
        _format_foreground_snapshot(snapshot)
        if snapshot
        else foreground_activity()
    )
    result: dict[str, Any] = {
        "read_only": True,
        "foreground": foreground,
        "media": read_now_playing(),
    }
    summary = _clean_activity_text(ambient_context, 1600)
    if summary:
        result["screen_activity"] = summary
    return result
