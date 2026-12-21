"""Incremental read-only Feishu polling into the local Amadeus workspace.

This is the first polling slice: two lightweight *existence probes* per source
(``@我`` groups and p2p chats), using a short time window and page size 1.
Only when a probe finds something do we fetch the complete window and append
new message IDs to ``inbox/YYYY-MM-DD.jsonl``.

It does not call a model, speak, notify, or touch Feishu read state.  The
watcher is not started automatically by pet_app yet.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from .feishu_lark import FeishuMessage, search_messages

SearchFn = Callable[..., list[FeishuMessage]]
SOURCES = ("at_me", "p2p")
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class PollReport:
    new_messages: list[FeishuMessage] = field(default_factory=list)
    probed: dict[str, bool] = field(default_factory=dict)
    checked_through: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    inbox_files: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def default_workspace() -> Path:
    # .../AmadeusPet/desktop_pet/work_agent/feishu_watcher.py -> install root/amadeus_workspace
    return Path(__file__).resolve().parents[2] / "amadeus_workspace"


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.astimezone()
    return value.replace(microsecond=0).isoformat()


class FeishuWatcher:
    """Small time-window poller with a persisted per-source checkpoint.

    Why not a raw "latest message time" query?  The Feishu chat-list result used
    by this CLI has no last-message-time field.  A true per-chat latest lookup
    is possible with ``im +chat-messages-list --page-size 1`` but costs one
    request per chat (there are dozens of chats).  A one-row message-search is
    the cheap global probe instead.
    """

    def __init__(
        self,
        workspace_dir: Path | str | None = None,
        *,
        overlap_seconds: int = 300,
        search_fn: SearchFn = search_messages,
        now_fn: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self.workspace = Path(workspace_dir) if workspace_dir else default_workspace()
        self.inbox_dir = self.workspace / "inbox"
        self.state_path = self.workspace / "state" / "feishu_watch.json"
        self.overlap_seconds = max(0, int(overlap_seconds))
        self._search = search_fn
        self._now = now_fn

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {"version": 1, "sources": {}, "seen_message_ids": []}
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"invalid watcher state: {self.state_path}") from exc
        if not isinstance(state, dict):
            raise ValueError(f"invalid watcher state: {self.state_path}")
        if not isinstance(state.get("sources"), dict):
            state["sources"] = {}
        if not isinstance(state.get("seen_message_ids"), list):
            state["seen_message_ids"] = []
        return state

    def _save_state(self, state: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(tmp, self.state_path)

    @staticmethod
    def _append_inbox(inbox_dir: Path, message: FeishuMessage, fetched_at: str) -> Path:
        day = message.create_time[:10]
        if not _DAY_RE.match(day):
            day = fetched_at[:10]
        path = inbox_dir / f"{day}.jsonl"
        record = {"fetched_at": fetched_at, **message.as_dict()}
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
        return path

    def poll_once(self, now: datetime | None = None) -> PollReport:
        """Run one cheap probe/fetch cycle.  No network I/O is done if injected."""
        current = now or self._now()
        if current.tzinfo is None:
            current = current.astimezone()
        current = current.replace(microsecond=0)
        end = _iso(current)

        state = self._load_state()
        sources = state["sources"]
        seen_list: list[str] = [str(value) for value in state["seen_message_ids"]]
        seen_set = set(seen_list)
        report = PollReport()
        inbox_files: set[Path] = set()

        for kind in SOURCES:
            source = sources.get(kind) if isinstance(sources.get(kind), dict) else {}
            cursor_text = source.get("checked_through")
            cursor = current
            if cursor_text:
                try:
                    cursor = datetime.fromisoformat(str(cursor_text))
                except ValueError:
                    cursor = current
                if cursor.tzinfo is None:
                    cursor = cursor.astimezone()
            start = cursor - timedelta(seconds=self.overlap_seconds)
            if start >= current:
                # Clock moved backwards; don't move the saved cursor backwards.
                report.errors[kind] = "clock is earlier than the saved checkpoint"
                continue
            start_text = _iso(start)
            try:
                # One-row, one-page existence probe: no full message body pull
                # is needed when there is nothing new.
                probe = self._search(
                    kind,
                    start=start_text,
                    end=end,
                    page_size=1,
                    page_limit=1,
                )
                report.probed[kind] = bool(probe)
                if probe:
                    batch = self._search(
                        kind,
                        start=start_text,
                        end=end,
                        page_size=50,
                        page_limit=10,
                    )
                    if not batch:
                        raise RuntimeError(
                            "probe returned a message but the full window was empty"
                        )
                    for message in batch:
                        if message.message_id and message.message_id not in seen_set:
                            seen_set.add(message.message_id)
                            seen_list.append(message.message_id)
                            report.new_messages.append(message)
                source["checked_through"] = end
                sources[kind] = source
                report.checked_through[kind] = end
            except Exception as exc:  # keep the cursor so the next poll retries
                report.errors[kind] = f"{type(exc).__name__}: {exc}"[:500]

        report.new_messages.sort(key=lambda m: (m.create_time, m.message_id))
        if report.new_messages:
            self.inbox_dir.mkdir(parents=True, exist_ok=True)
            for message in report.new_messages:
                inbox_files.add(self._append_inbox(self.inbox_dir, message, end))

        state["version"] = 1
        state["sources"] = sources
        state["seen_message_ids"] = seen_list[-1000:]
        state["updated_at"] = end
        state["overlap_seconds"] = self.overlap_seconds
        self._save_state(state)
        report.inbox_files = sorted(str(path) for path in inbox_files)
        return report


class FeishuWatchLoop:
    """Daemon polling loop for pet_app; records only into the local workspace."""

    def __init__(
        self,
        watcher: FeishuWatcher,
        *,
        interval_seconds: float = 30.0,
        log_fn: Callable[[str], None] | None = None,
        on_poll: Callable[[PollReport], None] | None = None,
    ) -> None:
        self.watcher = watcher
        self.interval_seconds = max(5.0, float(interval_seconds))
        self._log = log_fn or (lambda _message: None)
        self._on_poll = on_poll
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_report: PollReport | None = None
        self.last_error = ""
        self._last_pipeline_error = ""

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(
            target=self._run, name="amadeus-feishu-watch", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        self._wake_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=max(0.0, timeout))

    def set_interval(self, interval_seconds: float) -> float:
        """Change the polling period and wake an idle loop to apply it now."""
        new_interval = max(5.0, float(interval_seconds))
        if abs(new_interval - self.interval_seconds) < 1e-6:
            return self.interval_seconds
        self.interval_seconds = new_interval
        self._log(f"feishu work interval updated interval={new_interval:g}s")
        if self._thread is not None and self._thread.is_alive():
            self._wake_event.set()
        return self.interval_seconds

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                report = self.watcher.poll_once()
                self.last_report = report
                if report.new_messages:
                    sources = sorted({message.source for message in report.new_messages})
                    self._log(
                        "feishu watch new_messages="
                        f"{len(report.new_messages)} sources={','.join(sources)}"
                    )
                if report.errors:
                    error = json.dumps(report.errors, ensure_ascii=False)
                    if error != self.last_error:
                        self._log(f"feishu watch partial_error={error[:400]}")
                    self.last_error = error
                elif self.last_error:
                    self._log("feishu watch recovered")
                    self.last_error = ""
                if self._on_poll is not None:
                    try:
                        self._on_poll(report)
                    except Exception as exc:
                        error = f"{type(exc).__name__}: {exc}"[:500]
                        if error != self._last_pipeline_error:
                            self._log(f"feishu work pipeline failed={error}")
                        self._last_pipeline_error = error
                    else:
                        self._last_pipeline_error = ""
            except Exception as exc:  # keep the daemon alive; retry next interval
                error = f"{type(exc).__name__}: {exc}"[:500]
                if error != self.last_error:
                    self._log(f"feishu watch failed={error}")
                self.last_error = error
            self._wake_event.wait(self.interval_seconds)
            self._wake_event.clear()


def _main() -> None:
    parser = argparse.ArgumentParser(description="Amadeus 飞书只读轮询（第一阶段）")
    parser.add_argument("--workspace", default=str(default_workspace()))
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=float, default=30.0)
    args = parser.parse_args()
    watcher = FeishuWatcher(args.workspace)
    while True:
        report = watcher.poll_once()
        print(
            json.dumps(
                {
                    "ok": report.ok,
                    "new_messages": len(report.new_messages),
                    "probed": report.probed,
                    "checked_through": report.checked_through,
                    "errors": report.errors,
                    "inbox_files": report.inbox_files,
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        if args.once:
            return
        time.sleep(max(5.0, args.interval))


if __name__ == "__main__":
    _main()
