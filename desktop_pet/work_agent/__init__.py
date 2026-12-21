"""Local Feishu work-area integration for the Amadeus desktop pet.

Reads messages with the bundled lark-cli in its own isolated profile, runs the
structured triage pipeline and queues desktop reminders.  It never sends
messages or writes to Feishu.
"""

from .feishu_lark import (
    FeishuMessage,
    LarkCliError,
    find_lark_cli,
    search_at_me,
    search_p2p,
)
from .feishu_watcher import FeishuWatcher, FeishuWatchLoop, PollReport, default_workspace
from .dnd_guard import is_safe_to_speak, notification_state
from .pipeline import WorkAnalysis, WorkPipeline, WorkPipelineError
from .feishu_docs import DocumentDigest, DocumentDigestError, DocumentDigestPipeline
from .document_qa import DocumentQaError, DocumentQaWorker, DocumentQuestionService
from .feishu_tasks import (
    FeishuTaskError,
    FeishuTaskWorker,
    load_task_cache,
    sync_incomplete_tasks,
)

__all__ = [
    "FeishuMessage",
    "FeishuWatchLoop",
    "FeishuWatcher",
    "DocumentDigest",
    "DocumentDigestError",
    "DocumentDigestPipeline",
    "DocumentQaError",
    "DocumentQaWorker",
    "DocumentQuestionService",
    "FeishuTaskError",
    "FeishuTaskWorker",
    "LarkCliError",
    "PollReport",
    "WorkAnalysis",
    "WorkPipeline",
    "WorkPipelineError",
    "default_workspace",
    "find_lark_cli",
    "is_safe_to_speak",
    "load_task_cache",
    "notification_state",
    "search_at_me",
    "search_p2p",
    "sync_incomplete_tasks",
]
