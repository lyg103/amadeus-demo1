"""Read the current user's unfinished Feishu tasks and cache them locally.

Only tasks assigned to the current user count as unfinished tasks.  The task
list endpoint already returns full details (parent, due date, update time,
members), so no per-task ``tasks get`` calls are needed for the initial batch.
Accessible subtasks are expanded recursively; another user's task or an
inaccessible subtask is skipped instead of failing the whole sync.  For every
mine task with a parent GUID, the parent chain is fetched as read-only context
even when a parent is assigned to another user.  Inaccessible ancestors are
skipped, and a mine task whose parent cannot be read is still shown as a root.

The cache lives in ``amadeus_workspace/state/feishu_tasks.json``.  Entries are
merged by GUID using ``updated_at`` so an older response can never overwrite a
newer cached task.
"""
from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from .feishu_lark import LarkCliError, _run_json

TASK_STATE_REL = Path("state") / "feishu_tasks.json"
TASK_STATE_VERSION = 1
MAX_TASK_PAGES = 20
MAX_SUBTASK_CALLS = 80
MAX_ANCESTOR_CALLS = 160
MAX_ANCESTOR_WORKERS = 2
MAX_TASKS = 500
TASK_LOG_PREFIX = "feishu task sync"


class FeishuTaskError(RuntimeError):
    """Feishu tasks could not be read or synchronized."""


def _one_line(value: Any, limit: int = 500) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _ms(value: Any) -> int:
    try:
        return int(float(str(value or "0")))
    except (TypeError, ValueError):
        return 0


def _iso_local(value: Any) -> str:
    number = _ms(value)
    if number <= 0:
        return ""
    try:
        return datetime.fromtimestamp(number / 1000, tz=timezone.utc).astimezone().isoformat(
            timespec="seconds"
        )
    except (OverflowError, OSError, ValueError):
        return ""


def _is_incomplete(task: dict[str, Any]) -> bool:
    if bool(task.get("completed")):
        return False
    if _ms(task.get("completed_at")):
        return False
    status = str(task.get("status") or "").lower()
    return status not in ("done", "completed")


def _is_mine(task: dict[str, Any], open_id: str) -> bool:
    if not open_id:
        return False
    members = task.get("members")
    if not isinstance(members, list):
        return False
    return any(
        isinstance(member, dict)
        and member.get("role") == "assignee"
        and member.get("type") == "user"
        and str(member.get("id") or "") == open_id
        for member in members
    )


def _normalize_task(task: dict[str, Any]) -> dict[str, Any] | None:
    guid = str(task.get("guid") or "").strip()
    summary = _one_line(task.get("summary"), 500)
    if not guid or not summary:
        return None
    due = task.get("due") if isinstance(task.get("due"), dict) else {}
    due_ms = _ms(due.get("timestamp"))
    updated_at = str(task.get("updated_at") or "")
    created_at = str(task.get("created_at") or "")
    return {
        "guid": guid,
        "summary": summary,
        "status": str(task.get("status") or "todo"),
        "parent_task_guid": str(task.get("parent_task_guid") or "").strip(),
        "subtask_count": max(0, _ms(task.get("subtask_count"))),
        "updated_at": updated_at,
        "updated_at_iso": _iso_local(updated_at),
        "created_at": created_at,
        "created_at_iso": _iso_local(created_at),
        "due_at": _iso_local(due_ms),
        "due_ts_ms": due_ms,
        "due_is_all_day": bool(due.get("is_all_day")),
        "url": str(task.get("url") or ""),
    }


def _current_user_open_id() -> str:
    try:
        status = _run_json(["auth", "status", "--json"], timeout=30)
    except LarkCliError as exc:
        raise FeishuTaskError("无法读取当前飞书用户身份，请检查飞书连接。") from exc
    user = (status.get("identities") or {}).get("user") or {}
    open_id = str(user.get("openId") or "").strip()
    if not open_id:
        raise FeishuTaskError("飞书尚未完成用户授权，无法读取任务。")
    return open_id


def _list_my_tasks() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page_token = ""
    for _ in range(MAX_TASK_PAGES):
        args = [
            "task",
            "tasks",
            "list",
            "--completed=false",
            "--type",
            "my_tasks",
            "--page-size",
            "100",
            "--as",
            "user",
        ]
        if page_token:
            args.extend(["--page-token", page_token])
        try:
            result = _run_json(args, timeout=90)
        except LarkCliError as exc:
            detail = str(exc).lower()
            if any(word in detail for word in ("permission", "scope", "unauthorized")):
                raise FeishuTaskError(
                    "飞书任务读取权限不足，请在飞书工作区设置中重新授权任务权限。"
                ) from exc
            raise FeishuTaskError("无法读取飞书任务，请检查飞书连接。") from exc
        data = result.get("data") or {}
        rows = data.get("items") or []
        if isinstance(rows, list):
            items.extend(row for row in rows if isinstance(row, dict))
        if len(items) > MAX_TASKS:
            items = items[:MAX_TASKS]
            return items
        if not data.get("has_more"):
            return items
        page_token = str(data.get("page_token") or "")
        if not page_token:
            break
    raise FeishuTaskError("飞书任务列表没有读取完整，请稍后重试。")


def _list_subtasks(parent_guid: str) -> list[dict[str, Any]]:
    result = _run_json(
        [
            "task",
            "subtasks",
            "list",
            "--task-guid",
            parent_guid,
            "--page-size",
            "100",
            "--page-all",
            "--page-limit",
            "10",
            "--as",
            "user",
        ],
        timeout=60,
    )
    data = result.get("data") or {}
    rows = data.get("items") or []
    if not isinstance(rows, list):
        return []
    if data.get("has_more"):
        raise FeishuTaskError("子任务列表没有读取完整。")
    return [row for row in rows if isinstance(row, dict)]


def _get_task(task_guid: str) -> dict[str, Any]:
    args = ["task", "tasks", "get", "--task-guid", task_guid, "--as", "user"]
    result: dict[str, Any] | None = None
    for attempt in range(3):
        try:
            result = _run_json(args, timeout=60)
            break
        except LarkCliError as exc:
            detail = str(exc).lower()
            rate_limited = any(
                marker in detail
                for marker in ("frequency limit", "rate limit", "too many requests", "429")
            )
            if not rate_limited or attempt >= 2:
                raise
            time.sleep(0.8 * (attempt + 1))
    if result is None:
        raise FeishuTaskError("飞书任务详情请求失败。")
    task = (result.get("data") or {}).get("task") or result.get("task")
    if not isinstance(task, dict):
        raise FeishuTaskError("飞书任务详情返回为空。")
    return task


def fetch_incomplete_tasks(
    log_fn: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Fetch my unfinished tasks, their accessible subtasks and parent chain."""
    log = log_fn or (lambda _message: None)
    open_id = _current_user_open_id()
    raw_my_tasks = _list_my_tasks()
    known: dict[str, dict[str, Any]] = {}
    queue: list[dict[str, Any]] = []

    for raw in raw_my_tasks:
        if not _is_mine(raw, open_id) or not _is_incomplete(raw):
            continue
        task = _normalize_task(raw)
        if task is None:
            continue
        task["is_mine"] = True
        previous = known.get(task["guid"])
        if previous is None or _ms(task.get("updated_at")) >= _ms(previous.get("updated_at")):
            known[task["guid"]] = task
        if task["subtask_count"] > 0:
            queue.append(task)

    processed: set[str] = set()
    subtask_calls = 0
    skipped_permission = 0
    while queue and subtask_calls < MAX_SUBTASK_CALLS and len(known) < MAX_TASKS:
        parent = queue.pop(0)
        parent_guid = str(parent.get("guid") or "")
        if not parent_guid or parent_guid in processed:
            continue
        processed.add(parent_guid)
        subtask_calls += 1
        try:
            raw_children = _list_subtasks(parent_guid)
        except LarkCliError:
            skipped_permission += 1
            continue
        except FeishuTaskError:
            skipped_permission += 1
            continue
        for raw in raw_children:
            if not _is_mine(raw, open_id) or not _is_incomplete(raw):
                continue
            task = _normalize_task(raw)
            if task is None or len(known) >= MAX_TASKS:
                continue
            task["is_mine"] = True
            previous = known.get(task["guid"])
            if previous is None or _ms(task.get("updated_at")) >= _ms(previous.get("updated_at")):
                known[task["guid"]] = task
            if task.get("subtask_count", 0) > 0 and task["guid"] not in processed:
                queue.append(task)

    if subtask_calls >= MAX_SUBTASK_CALLS and queue:
        log(f"{TASK_LOG_PREFIX}: subtask expansion capped calls={subtask_calls}")

    # A subtask assigned to me often belongs to a parent assigned to somebody
    # else.  Fetch the parent chain anyway so the card can show that context;
    # unreadable ancestors are skipped and the mine task remains a root.
    pending = {
        str(task.get("parent_task_guid") or "")
        for task in known.values()
        if task.get("parent_task_guid") and str(task.get("parent_task_guid")) not in known
    }
    pending.discard("")
    ancestor_calls = 0
    ancestors_skipped = 0
    processed_ancestors: set[str] = set()
    while pending and ancestor_calls < MAX_ANCESTOR_CALLS and len(known) < MAX_TASKS:
        room = min(
            MAX_ANCESTOR_WORKERS,
            MAX_ANCESTOR_CALLS - ancestor_calls,
            MAX_TASKS - len(known),
        )
        batch = sorted(guid for guid in pending if guid not in known)[:room]
        if not batch:
            break
        pending.difference_update(batch)
        processed_ancestors.update(batch)
        ancestor_calls += len(batch)

        def load_one(guid: str) -> tuple[str, dict[str, Any] | None, Exception | None]:
            try:
                return guid, _get_task(guid), None
            except (LarkCliError, FeishuTaskError) as exc:
                return guid, None, exc

        with ThreadPoolExecutor(max_workers=len(batch), thread_name_prefix="feishu-task-parent") as pool:
            loaded = list(pool.map(load_one, batch))
        for guid, raw, error in loaded:
            if raw is None:
                ancestors_skipped += 1
                continue
            if guid in known:
                continue
            task = _normalize_task(raw)
            if task is None:
                continue
            task["is_mine"] = _is_mine(raw, open_id)
            known[guid] = task
            grandparent = str(task.get("parent_task_guid") or "")
            if (
                grandparent
                and grandparent not in known
                and grandparent not in processed_ancestors
            ):
                pending.add(grandparent)

    if ancestor_calls >= MAX_ANCESTOR_CALLS and pending:
        log(f"{TASK_LOG_PREFIX}: ancestor expansion capped calls={ancestor_calls}")
    if ancestors_skipped:
        log(f"{TASK_LOG_PREFIX}: ancestor calls skipped={ancestors_skipped}")
    mine_count = sum(1 for task in known.values() if task.get("is_mine", True))
    context_count = len(known) - mine_count
    log(
        f"{TASK_LOG_PREFIX}: fetched mine={mine_count} context={context_count} "
        f"initial={len(raw_my_tasks)} with_subtasks={subtask_calls} "
        f"skipped_permission={skipped_permission} ancestors={ancestor_calls} "
        f"ancestors_skipped={ancestors_skipped}"
    )
    return list(known.values())


def _task_state_path(workspace_dir: Path | str | None = None) -> Path:
    workspace = (
        Path(workspace_dir)
        if workspace_dir
        else Path(__file__).resolve().parents[2] / "amadeus_workspace"
    )
    return workspace / TASK_STATE_REL


def load_task_cache(workspace_dir: Path | str | None = None) -> dict[str, Any]:
    path = _task_state_path(workspace_dir)
    empty = {"version": TASK_STATE_VERSION, "synced_at": "", "tasks": []}
    if not path.exists():
        return empty
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        return empty
    tasks = [
        task
        for task in data["tasks"]
        if isinstance(task, dict) and task.get("guid") and task.get("summary")
    ]
    return {
        "version": TASK_STATE_VERSION,
        "synced_at": str(data.get("synced_at") or ""),
        "tasks": tasks,
    }


def _save_task_cache(workspace_dir: Path | str | None, payload: dict[str, Any]) -> None:
    path = _task_state_path(workspace_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def _merge_by_updated_at(
    old_tasks: list[dict[str, Any]], fresh_tasks: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int, int, int]:
    old_by = {str(t.get("guid")): t for t in old_tasks if isinstance(t, dict) and t.get("guid")}
    fresh_by = {
        str(t.get("guid")): t for t in fresh_tasks if isinstance(t, dict) and t.get("guid")
    }
    merged: dict[str, dict[str, Any]] = {}
    updated = 0
    for guid, fresh in fresh_by.items():
        old = old_by.get(guid)
        if old is not None and _ms(old.get("updated_at")) > _ms(fresh.get("updated_at")):
            merged[guid] = old
        else:
            merged[guid] = fresh
        if old is not None and old != merged[guid]:
            updated += 1
    added = len(set(fresh_by) - set(old_by))
    removed = len(set(old_by) - set(fresh_by))
    tasks = sorted(
        merged.values(),
        key=lambda task: (
            int(task.get("due_ts_ms") or 0) <= 0,
            int(task.get("due_ts_ms") or 0),
            -_ms(task.get("updated_at")),
        ),
    )
    return tasks, added, updated, removed


def sync_incomplete_tasks(
    workspace_dir: Path | str | None = None,
    log_fn: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Fetch and persist a merged snapshot; returns it with change counts."""
    log = log_fn or (lambda _message: None)
    old = load_task_cache(workspace_dir)
    fresh = fetch_incomplete_tasks(log_fn=log)
    tasks, added, updated, removed = _merge_by_updated_at(old.get("tasks") or [], fresh)
    synced_at = datetime.now().astimezone().isoformat(timespec="seconds")
    _save_task_cache(
        workspace_dir,
        {
            "version": TASK_STATE_VERSION,
            "synced_at": synced_at,
            "tasks": tasks,
        },
    )
    log(
        f"{TASK_LOG_PREFIX}: synced total={len(tasks)} added={added} "
        f"updated={updated} removed={removed}"
    )
    return {
        "tasks": tasks,
        "synced_at": synced_at,
        "added": added,
        "updated": updated,
        "removed": removed,
    }


class FeishuTaskWorker(QObject):
    """One-at-a-time background task sync."""

    started = Signal(str)
    succeeded = Signal(dict)
    failed = Signal(str, str)

    def __init__(
        self,
        workspace_dir: Path | str | None = None,
        log_fn: Callable[[str], None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.workspace = Path(workspace_dir) if workspace_dir else None
        self.log_fn = log_fn
        self.busy = False

    def request(self, reason: str = "manual") -> bool:
        if self.busy:
            return False
        self.busy = True
        self.started.emit(reason)

        def run() -> None:
            try:
                result = sync_incomplete_tasks(self.workspace, log_fn=self.log_fn)
            except Exception as exc:
                self.busy = False
                message = (
                    str(exc)[:400]
                    if isinstance(exc, FeishuTaskError)
                    else f"{type(exc).__name__}: {str(exc)[:300]}"
                )
                self.failed.emit(reason, message)
                return
            result["reason"] = reason
            self.busy = False
            self.succeeded.emit(result)

        threading.Thread(
            target=run,
            name="amadeus-feishu-tasks",
            daemon=True,
        ).start()
        return True
