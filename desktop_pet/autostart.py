"""Per-user Windows startup entry for the desktop pet (HKCU Run key)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

try:
    import winreg
except ImportError:  # pragma: no cover - this app targets Windows
    winreg = None

RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "AmadeusDesktopPet"


def autostart_command() -> str:
    """Command Windows should run at sign-in for the current app location."""
    executable = Path(sys.executable).resolve()
    pythonw = executable.with_name("pythonw.exe")
    if pythonw.is_file():
        executable = pythonw
    script = Path(__file__).resolve().parent / "pet_app.py"
    return subprocess.list2cmdline([str(executable), str(script)])


def is_enabled() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_SUBKEY) as key:
            value, _value_type = winreg.QueryValueEx(key, VALUE_NAME)
    except FileNotFoundError:
        return False
    except OSError:
        return False
    return bool(str(value).strip())


def set_enabled(enabled: bool) -> tuple[bool, str]:
    """Create or remove the startup value.  Never raises for registry errors."""
    if winreg is None:
        return False, "当前系统不支持 Windows 开机启动"
    try:
        if enabled:
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_SET_VALUE
                ) as key:
                    winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
    except OSError as exc:
        return False, f"写入开机启动设置失败（{type(exc).__name__}）"
    return True, ""
