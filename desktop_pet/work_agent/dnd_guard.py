"""Very small Windows do-not-disturb check for spoken work reminders.

``SHQueryUserNotificationState`` returns 5 (QUNS_ACCEPTS_NOTIFICATIONS) when
normal notification presentation is appropriate.  Full-screen apps,
presentations and Focus Assist report other states, so the reminder should be
archived/bubbled without voice in those cases.
"""
from __future__ import annotations

import ctypes
import sys

_QUNS_ACCEPTS_NOTIFICATIONS = 5


def notification_state() -> int | None:
    if sys.platform != "win32":
        return None
    try:
        state = ctypes.c_int(0)
        hr = ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    except Exception:
        return None
    return int(state.value) if hr == 0 else None


def is_safe_to_speak() -> bool:
    """Fail closed: only an explicit normal-notification state permits TTS."""
    if sys.platform != "win32":
        return True
    return notification_state() == _QUNS_ACCEPTS_NOTIFICATIONS
