"""Amadeus minimal desktop-pet loop.

Run with the .petenv Python (Qt + live2d-py + sounddevice).  The Irodori TTS
worker is started as a child process using its own Python environment.
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf
from OpenGL.GL import glViewport
from PySide6.QtCore import QLocale, QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCursor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import live2d
import autostart
import desktop_context
import llm_compat
from agent_tools import build_desktop_tool_registry
from agent_dialogs import AgentConfirmationDialog, AgentTraceDialog
from agent_risk import DeepSeekRiskJudge
from agent_summary import DeepSeekStepSummarizer
from agent_browser import BrowserSession
from desktop_agent import AgentController, DeepSeekAgentModel
from deepseek_client import (
    DeepSeekClient,
    FEISHU_DOC_TTS_MODES,
    FEISHU_REMINDER_LEVELS,
    REPLY_LANGUAGES,
    THINKING_LEVELS,
    TONE_PRESETS,
    load_config,
    save_config,
)
from speech_bubble import SpeechBubble
from document_bubble import DocumentBubble, build_document_digest_html, build_task_list_html
from memory_store import (
    CORE_SLOT_LABELS,
    CORE_SLOT_LIMITS,
    MEMORY_CONSOLIDATION_BATCH_MESSAGES,
    MEMORY_CONSOLIDATE_THRESHOLD_MESSAGES,
    MEMORY_IDLE_SECONDS,
    MEMORY_STARTUP_DELAY_MS,
    MemoryStore,
    normalize_text,
)
from memory_consolidator import EmbeddingBackfillWorker, MemoryConsolidator
from vector_memory import (
    DEFAULT_EMBEDDING_MIN_SIMILARITY,
    build_embedder_from_config,
    is_loopback_url,
    is_valid_http_url,
)
from work_agent import (
    DocumentDigestPipeline,
    DocumentQaWorker,
    FeishuWatcher,
    FeishuWatchLoop,
    FeishuTaskWorker,
    WorkPipeline,
    is_safe_to_speak,
    load_task_cache,
)
from feishu_work_settings_dialog import FeishuWorkSettingsDialog
from conversation_task_dialog import ConversationTaskSettingsDialog
from screen_awareness import (
    SCREEN_AWARENESS_DEFAULT_INTERVAL,
    SCREEN_AWARENESS_MAX_INTERVAL,
    SCREEN_AWARENESS_MIN_INTERVAL,
    ScreenAwarenessSettingsDialog,
    ScreenAwarenessWorker,
    encode_screen_image,
    foreground_window_info,
    is_sensitive_window_title,
)

ROOT = Path(__file__).resolve().parent.parent
PET_DIR = Path(__file__).resolve().parent
APP_ICON = ROOT / "assets" / "amadeus.ico"
WORKSPACE_DIR = ROOT / "amadeus_workspace"
WORK_WATCH_INTERVAL_SECONDS = 30.0
_WORK_URGENCY_RANK = {"low": 1, "medium": 2, "high": 3}
RUNTIME_DIR = PET_DIR / "runtime"
MEMORY_DB = RUNTIME_DIR / "amadeus_memory.db"
MEMORY_RETRY_INTERVAL_MS = 15 * 60 * 1000
AVATARS = {
    "amadeus": {
        "label": "Amadeus 白大褂",
        "model_json": ROOT / "assets" / "live2d" / "amadeus_l_kurisu" / "kurisu.model3.json",
        "talk_motion": "Talk",
        # Trim another third off the canvas height while keeping the rendered
        # character at the same pixel size: this is a crop, not a rescale of
        # the avatar.  It keeps the head and shoulders/upper chest.
        "window_size": (265, 265),
        "canvas_height": 131,
        "view_scale": 2.40,
        "view_offset": (0.0, -1.25),
    },
    "kurisu04": {
        "label": "Kurisu04 全身立绘",
        "model_json": ROOT / "assets" / "live2d" / "kurisu04" / "Kurisu04.model3.json",
        # Kurisu04 has Idle/Breathe but no dedicated Talk motion; its Idle
        # continues while the mouth parameter is driven by the audio envelope.
        "talk_motion": None,
        "window_size": (480, 720),
        "canvas_height": 586,
        "view_scale": 1.0,
        "view_offset": (0.0, 0.0),
    },
}
WORKER_SCRIPT = PET_DIR / "tts_worker.py"
IRODORI_PYTHON = ROOT / "Irodori-TTS" / ".venv" / "Scripts" / "python.exe"
LOG_FILE = RUNTIME_DIR / "pet.log"
WORKER_LOG = RUNTIME_DIR / "tts_worker.log"
TTS_WAV = RUNTIME_DIR / "tts_current.wav"
SPEECH_CPP_EXE = ROOT / "tts_cpp" / "speech.exe"
SPEECH_CPP_MODEL = ROOT / "tts_cpp" / "models" / "Irodori-TTS-1.3B-MF-v5-Q8_0.gguf"
SPEECH_CPP_VOICE = ROOT / "tts_cpp" / "voices" / "amadeus.voice.gguf"
SPEECH_CPP_BRIDGE = PET_DIR / "speech_cpp_worker.py"

DEFAULT_TEXT = "[calm, matter-of-fact]マスター、おはよう。今日もよろしくね。"
DEFAULT_CAPTION = "落ち着いた、親しみのある会話口調。明るすぎず、自然な速さで。"
DEFAULT_BUBBLE_TEXT = "マスター、おはよう。今日もよろしくね。"
DEFAULT_BUBBLE_TEXT_ZH = "早上好。今天也请多指教，我会好好陪着你的。"
MOUTH_PARAM = "ParamMouthOpenY"
THINKING_FACE_PARAM = "Param8"
EYE_SMILE_PARAM = "ParamEyeRSmile"
PAT_SMILE_VALUE = 0.8
THINKING_FACE_TONES = frozenset({"思考", "认真"})
SPEECH_CHUNK_MAX_CHARS = 90
PET_MENU_STYLE = """
QMenu { background-color: #121110; color: #F7C686; border: 1px solid #E87A24; padding: 6px; }
QMenu::item { padding: 6px 22px 6px 12px; border-radius: 4px; }
QMenu::item:selected { background-color: #332317; }
QMenu::item:disabled { color: #9a8066; }
QMenu::separator { height: 1px; background: rgba(232, 122, 36, 80); margin: 5px 8px; }
"""


class WorkReminderBridge(QObject):
    """Thread-safe bridge from the Feishu polling thread to the pet window."""

    reminderReady = Signal(dict)


def split_for_speech(text: str, max_chars: int = SPEECH_CHUNK_MAX_CHARS) -> list[str]:
    """Split a long Japanese reply at natural boundaries for sequential TTS.

    Each chunk stays comfortably below Irodori's 60-second single-generation
    limit.  Sentence punctuation is preferred; overly long sentences fall back
    to commas, then a hard character cut.
    """
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    terminal = re.compile(r"[。！？!?]+[」』】）)\]]*|…{2,}[」』】）)\]]*")
    pieces: list[str] = []
    last = 0
    for match in terminal.finditer(text):
        end = match.end()
        if end > last:
            piece = text[last:end].strip()
            if piece:
                pieces.append(piece)
            last = end
    if last < len(text):
        tail = text[last:].strip()
        if tail:
            pieces.append(tail)

    units: list[str] = []
    for piece in pieces:
        if len(piece) <= max_chars:
            units.append(piece)
            continue
        clauses = re.split(r"(?<=[、，,；;：:])", piece)
        buf = ""
        for clause in clauses:
            if len(clause) > max_chars:
                if buf:
                    units.append(buf)
                    buf = ""
                while len(clause) > max_chars:
                    units.append(clause[:max_chars])
                    clause = clause[max_chars:]
                if clause:
                    units.append(clause)
            elif len(buf) + len(clause) <= max_chars:
                buf += clause
            else:
                if buf:
                    units.append(buf)
                buf = clause
        if buf:
            units.append(buf)

    chunks: list[str] = []
    buf = ""
    for unit in units:
        if buf and len(buf) + len(unit) > max_chars:
            chunks.append(buf.strip())
            buf = ""
        buf += unit
    if buf.strip():
        chunks.append(buf.strip())
    return chunks or [text]


def display_spans_for_speech(display_len: int, speech_chunks: list[str]) -> list[tuple[int, int]]:
    """Map Japanese speech chunks onto proportional display-text spans.

    Chinese display text and its Japanese voice passage have different
    character counts.  Dividing the visible text in proportion to each speech
    chunk's length keeps the typewriter moving in step with all audio chunks
    and guarantees the entire display text is revealed at the end.
    """
    if not speech_chunks or display_len <= 0:
        return []
    total = sum(len(c) for c in speech_chunks)
    if total <= 0:
        return [(0, display_len)]
    spans: list[tuple[int, int]] = []
    start = 0
    consumed = 0
    for i, chunk in enumerate(speech_chunks):
        consumed += len(chunk)
        end = display_len if i == len(speech_chunks) - 1 else round(display_len * consumed / total)
        end = max(start, min(display_len, end))
        spans.append((start, end))
        start = end
    return spans


def log_event(message: str) -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now().isoformat(timespec='milliseconds')} {message}"
    try:
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


class TtsClient(QObject):
    """Runs the resident Irodori worker and relays JSON-line events as Qt signals."""

    loading = Signal(dict)
    ready = Signal(dict)
    result = Signal(dict)
    error = Signal(str)
    workerExited = Signal(int)

    def __init__(self, model: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        self._seq = 0
        self._write_lock = threading.Lock()
        self._stderr = WORKER_LOG.open("w", encoding="utf-8")
        env = os.environ.copy()
        env.update({
            "HF_HUB_OFFLINE": "1",
            "HF_HUB_DISABLE_SYMLINKS_WARNING": "1",
            "PYTHONUTF8": "1",
        })
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        # The packaged build ships the lightweight speech.cpp/GGUF backend
        # (Vulkan on Intel/AMD/NVIDIA, CPU fallback).  The source checkout
        # without tts_cpp keeps using the full Irodori PyTorch worker.
        speech_files = {
            "speech.exe": SPEECH_CPP_EXE,
            "Q8_0 GGUF": SPEECH_CPP_MODEL,
            "voice.gguf": SPEECH_CPP_VOICE,
            "speech_cpp_worker.py": SPEECH_CPP_BRIDGE,
        }
        missing_speech = [name for name, path in speech_files.items() if not path.exists()]
        use_speech_cpp = not missing_speech
        if use_speech_cpp:
            # The UI already runs in .petenv; use that same interpreter rather
            # than assuming a fixed .venv folder name.
            argv = [sys.executable, "-u", str(SPEECH_CPP_BRIDGE), "--model", model]
            log_event("TTS backend=speech.cpp GGUF Q8_0 (Vulkan/CPU)")
        else:
            if not IRODORI_PYTHON.exists():
                log_event(
                    "TTS backend unavailable; missing speech.cpp files="
                    f"{missing_speech}; missing Irodori Python={IRODORI_PYTHON}"
                )
            argv = [str(IRODORI_PYTHON), "-u", str(WORKER_SCRIPT), "--model", model]
            log_event("TTS backend=Irodori PyTorch worker")
        self.proc = subprocess.Popen(
            argv,
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._stderr,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
            env=env,
        )
        self._reader = threading.Thread(target=self._read_loop, name="tts-worker-reader", daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        assert self.proc.stdout is not None
        try:
            for raw in self.proc.stdout:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    log_event(f"worker non-json: {raw[:300]}")
                    continue
                kind = msg.get("type")
                if kind == "loading":
                    self.loading.emit(msg)
                elif kind == "ready":
                    self.ready.emit(msg)
                elif kind == "result":
                    self.result.emit(msg)
                elif kind in ("error", "fatal"):
                    detail = msg.get("error", "unknown TTS worker error")
                    log_event(f"worker {kind}: {detail}")
                    self.error.emit(str(detail))
                elif kind == "bye":
                    log_event("worker said bye")
        except Exception as exc:
            log_event(f"worker reader exception: {type(exc).__name__}: {exc}")
        finally:
            code = self.proc.poll()
            if code is None:
                try:
                    code = self.proc.wait(timeout=2)
                except Exception:
                    code = -1
            self.workerExited.emit(int(code))

    def say(self, text: str, caption: str, out: Path) -> str:
        self._seq += 1
        request_id = f"say-{self._seq}"
        payload = {
            "type": "say",
            "id": request_id,
            "text": text,
            "style_caption": caption,
            "out": str(out),
        }
        with self._write_lock:
            if self.proc.poll() is not None or self.proc.stdin is None:
                raise RuntimeError("TTS worker is not running")
            self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        return request_id

    def stop(self) -> None:
        proc = self.proc
        if proc.poll() is None:
            try:
                if proc.stdin is not None:
                    proc.stdin.write('{"type":"quit"}\n')
                    proc.stdin.flush()
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except Exception:
            pass
        try:
            self._stderr.close()
        except Exception:
            pass


class Live2DCanvas(QOpenGLWidget):
    """Transparent OpenGL Live2D canvas with drag-to-move and mouth override."""

    doubleClicked = Signal()
    rightClicked = Signal()

    def __init__(
        self,
        model_json: Path,
        talk_motion: str | None = "Talk",
        view_scale: float = 1.0,
        view_offset: tuple[float, float] = (0.0, 0.0),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.model_json = model_json
        self.talk_motion = talk_motion
        self.view_scale = float(view_scale)
        self.view_offset = (float(view_offset[0]), float(view_offset[1]))
        self.model: live2d.Model | None = None
        self.mouth = 0.0
        self.mouth_max = 1.0
        self.talking = False
        self._talk_open_frames = 0
        self._talk_peak = 0.0
        self._reaction_to_talk_pending = False
        self._pat_smile_active = False
        self._thinking_face_target = 0.0
        self._thinking_face = 0.0
        self._expression_clock = time.perf_counter()
        self._param_ids: set[str] = set()
        self._drag_offset = None
        self._drag_global = None
        self._dragged = False
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(100, 100)

    def initializeGL(self) -> None:  # noqa: N802 (Qt API)
        self.makeCurrent()
        live2d.glInit()
        self.model = live2d.Model()
        self.model.LoadModelJson(str(self.model_json))
        self._param_ids = set(self.model.GetParamIds())
        try:
            self.mouth_max = float(self.model.GetParamMaxById(MOUTH_PARAM))
        except Exception:
            self.mouth_max = 1.0
        log_event(
            f"Live2D loaded params={self.model.GetParamCount()} drawables={len(self.model.GetDrawableIds())} "
            f"motions={self.model.GetMotionGroups()} mouth_max={self.mouth_max}"
        )
        self.model.StartMotion("Idle", 0, live2d.MotionPriority.FORCE)
        # The widget timer redraws; Update() advances motions, breathing and blinking.
        self.startTimer(16)

    def resizeGL(self, w: int, h: int) -> None:  # noqa: N802
        glViewport(0, 0, w, h)
        if self.model is not None:
            self.model.Resize(w, h)

    def paintGL(self) -> None:  # noqa: N802
        live2d.clearBuffer(0.0, 0.0, 0.0, 0.0)
        if self.model is None:
            return
        self.model.Update()
        if self.talking and self._reaction_to_talk_pending and self.model.IsMotionFinished():
            resume = self.talk_motion or "Idle"
            try:
                self.model.StartMotion(resume, 0, live2d.MotionPriority.FORCE)
                log_event(f"reaction motion finished; {resume} motion resumed")
            except Exception as exc:
                log_event(f"reaction motion finished but {resume} motion failed: {type(exc).__name__}: {exc}")
            self._reaction_to_talk_pending = False
        value = max(0.0, min(self.mouth_max, float(self.mouth) * self.mouth_max))
        # Apply after Update(): the audio envelope must override motion curves for this frame.
        self.model.SetParamById(MOUTH_PARAM, value, 1.0)
        self._apply_expression_controls()
        # Framing: fit into the widget first, then zoom/pan for an upper-body view.
        self.model.SetOffset(self.view_offset[0], self.view_offset[1])
        self.model.SetScale(self.view_scale)
        if self.talking:
            self._talk_peak = max(self._talk_peak, value)
            if value >= 0.05:
                self._talk_open_frames += 1
        self.model.Draw()

    def _apply_expression_controls(self) -> None:
        """Layer the model's unused thinking/smile expressions after motion update."""
        if self.model is None:
            return
        now = time.perf_counter()
        dt = max(0.0, min(0.25, now - self._expression_clock))
        self._expression_clock = now
        if THINKING_FACE_PARAM in self._param_ids:
            self._thinking_face += (
                self._thinking_face_target - self._thinking_face
            ) * min(1.0, dt * 8.0)
            self.model.SetParamById(THINKING_FACE_PARAM, self._thinking_face, 1.0)
        if EYE_SMILE_PARAM in self._param_ids and "ParamEyeROpen" in self._param_ids:
            # ParamEyeRSmile needs the eye closed. Only use it during the
            # head-pat reaction (never as a permanent override of normal blinks).
            smiling = (
                self.talking
                and self._reaction_to_talk_pending
                and self._pat_smile_active
                and self.model.GetParamValueById("ParamEyeROpen") < 0.35
            )
            if smiling:
                self.model.SetParamById("ParamEyeROpen", 0.0, 1.0)
                self.model.SetParamById(EYE_SMILE_PARAM, PAT_SMILE_VALUE, 1.0)
            else:
                self.model.SetParamById(EYE_SMILE_PARAM, 0.0, 1.0)

    def set_thinking_face(self, active: bool) -> None:
        """Show the model's subtle thinking face while awaiting a reply."""
        self._thinking_face_target = 1.0 if active else 0.0

    def set_tone_face(self, tone: str) -> None:
        """Map the model's available expression to the LLM's tone label."""
        self._thinking_face_target = 1.0 if tone in THINKING_FACE_TONES else 0.0

    def timerEvent(self, event) -> None:  # noqa: N802
        self.update()

    def start_talk(self, motion: str | None = None) -> None:
        if self.model is not None:
            self.talking = True
            self._talk_open_frames = 0
            self._talk_peak = 0.0
            chosen = self.talk_motion if motion is None else motion
            if chosen == "Idle":
                chosen = None
            if chosen == "Talk" and not self.talk_motion:
                chosen = None
            self._reaction_to_talk_pending = bool(chosen and chosen != self.talk_motion)
            self._pat_smile_active = chosen == "PatReaction"
            if chosen:
                self.model.StartMotion(chosen, 0, live2d.MotionPriority.FORCE)
                log_event(f"motion {chosen} started")
            else:
                log_event("no dedicated talk motion; Idle continues while mouth follows audio")

    def stop_talk(self) -> None:
        self.mouth = 0.0
        if self.model is not None:
            self.model.StartMotion("Idle", 0, live2d.MotionPriority.FORCE)
            log_event(
                f"motion Idle restored; mouth_peak={self._talk_peak:.3f} "
                f"mouth_open_frames={self._talk_open_frames}"
            )
        self.talking = False
        self._reaction_to_talk_pending = False
        self._pat_smile_active = False
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            self._drag_global = event.globalPosition().toPoint()
            self._dragged = False
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self.rightClicked.emit()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            self._drag_global = None
            self._dragged = False
            self.doubleClicked.emit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.model is not None:
            local = event.position()
            self.model.Drag(float(local.x()), float(local.y()))
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            g = event.globalPosition().toPoint()
            if (g - self._drag_global).manhattanLength() >= 2:
                self._dragged = True
                self.window().move(g - self._drag_offset)
                self._drag_global = g
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            self._drag_global = None
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _center_gaze(self) -> None:
        # live2d.Model.Drag stores a persistent gaze target; without resetting
        # it after the cursor leaves, the eyes stay frozen in the last
        # direction indefinitely.  Dragging to the canvas center returns all
        # drag-driven eye/head parameters to their neutral pose smoothly.
        if self.model is not None:
            self.model.Drag(self.width() * 0.5, self.height() * 0.5)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._center_gaze()
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._center_gaze()
        super().hideEvent(event)


class _LegacyDebugPetWindow(QWidget):
    def __init__(self, tts_model: str, greet: bool, canvas: Live2DCanvas, window_size: tuple[int, int] = (480, 720)) -> None:
        super().__init__()
        self.allow_greeting = greet
        self.ready = False
        self.busy = False
        self.playing = False
        self.pending: tuple[str, str] | None = None
        self.audio: np.ndarray | None = None
        self.audio_sr = 48000
        self.envelope: np.ndarray | None = None
        self.envelope_step = 0.025
        self.play_start = 0.0
        self.play_duration = 0.0
        self.greeted = False

        self.setWindowTitle("Amadeus Desktop Pet")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(*window_size)
        mini = window_size[0] <= 300

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 6 if mini else 10)
        root_layout.setSpacing(0)
        self.canvas = canvas
        self.canvas.setParent(self)
        root_layout.addWidget(self.canvas, 1)

        self.bar = QFrame(self)
        self.bar.setObjectName("ControlBar")
        self.bar.setStyleSheet(
            """
            QFrame#ControlBar {
                background-color: rgba(25, 15, 21, 232);
                border: 1px solid rgba(255, 200, 220, 42);
                border-radius: 16px;
            }
            QLineEdit {
                background-color: rgba(255, 255, 255, 22);
                color: #f8e8ef;
                border: 1px solid rgba(255, 255, 255, 35);
                border-radius: 10px;
                padding: 8px 11px;
                font-size: 13px;
                selection-background-color: #9a3159;
            }
            QLineEdit:focus { border: 1px solid #bd5276; }
            QPushButton {
                background-color: #a83e61;
                color: white;
                border: none;
                border-radius: 10px;
                padding: 8px 14px;
                font-size: 13px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #bc4c71; }
            QPushButton:disabled { background-color: #59434e; color: #b8a6ae; }
            QPushButton#CloseButton {
                background-color: transparent;
                color: #bca8b2;
                padding: 3px 8px;
                font-size: 17px;
            }
            QPushButton#CloseButton:hover { color: white; background-color: rgba(255,255,255,25); }
            QLabel { color: #d6c3cc; font-size: 12px; background: transparent; }
            """
        )
        if mini:
            # Scale the controls to roughly the same 2/3 factor as the portrait.
            self.bar.setStyleSheet(self.bar.styleSheet() + """
                QFrame#ControlBar { border-radius: 11px; }
                QLineEdit { padding: 4px 7px; border-radius: 7px; font-size: 9px; }
                QPushButton { padding: 4px 9px; border-radius: 7px; font-size: 9px; }
                QPushButton#CloseButton { padding: 1px 5px; font-size: 14px; }
                QLabel { font-size: 9px; }
            """)
        bar_layout = QVBoxLayout(self.bar)
        bar_layout.setContentsMargins(*((7, 6, 7, 6) if mini else (12, 10, 12, 10)))
        bar_layout.setSpacing(4 if mini else 7)
        row1 = QHBoxLayout()
        self.text_edit = QLineEdit(DEFAULT_TEXT)
        self.text_edit.setPlaceholderText("输入日语台词，可带 [calm, matter-of-fact] 等标签")
        self.text_edit.setToolTip(DEFAULT_TEXT)
        self.text_edit.setClearButtonEnabled(True)
        self.say_button = QPushButton("生成并说")
        self.close_button = QPushButton("×")
        self.close_button.setObjectName("CloseButton")
        self.close_button.setToolTip("退出桌宠")
        self.close_button.setFixedWidth(22 if mini else 32)
        if mini:
            self.say_button.setText("说")
            self.say_button.setToolTip("生成并说")
        row1.addWidget(self.text_edit, 1)
        row1.addWidget(self.say_button)
        row1.addWidget(self.close_button)
        bar_layout.addLayout(row1)
        self.caption_edit = QLineEdit(DEFAULT_CAPTION)
        self.caption_edit.setPlaceholderText("Style caption（可留空）")
        self.caption_edit.setToolTip(DEFAULT_CAPTION)
        bar_layout.addWidget(self.caption_edit)
        self.status_label = QLabel("Live2D 启动中；TTS 模型加载中…")
        bar_layout.addWidget(self.status_label)
        root_layout.addWidget(self.bar, 0)

        self.say_button.clicked.connect(self.on_say_clicked)
        self.text_edit.returnPressed.connect(self.on_say_clicked)
        self.close_button.clicked.connect(self.close)

        self.client = TtsClient(tts_model, self)
        self.client.loading.connect(self.on_worker_loading)
        self.client.ready.connect(self.on_worker_ready)
        self.client.result.connect(self.on_tts_result)
        self.client.error.connect(self.on_tts_error)
        self.client.workerExited.connect(self.on_worker_exited)

        self.tick_timer = QTimer(self)
        self.tick_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.tick_timer.setInterval(16)
        self.tick_timer.timeout.connect(self.on_tick)
        self.tick_timer.start()

        self.move_to_login_screen()
        self.say_button.setEnabled(False)
        log_event(f"PetWindow constructed; model_json={canvas.model_json}; tts_model={tts_model}; greet={greet}")

    def move_to_login_screen(self) -> None:
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if screen is None:
            return
        g = screen.availableGeometry()
        self.move(g.right() - self.width() - 36, g.bottom() - self.height() - 24)

    def on_worker_loading(self, msg: dict) -> None:
        self.status_label.setText(f"TTS 加载中（{msg.get('model', 'mf')}）…")

    def on_worker_ready(self, msg: dict) -> None:
        self.ready = True
        log_event(f"worker ready: {msg}")
        self.status_label.setText(f"MeanFlow4 已就绪（加载 {msg.get('load_seconds', 0):.1f}s）")
        if self.allow_greeting and not self.greeted:
            self.greeted = True
            self.start_saying(DEFAULT_TEXT, DEFAULT_CAPTION)
        elif self.pending is not None:
            text, caption = self.pending
            self.pending = None
            self.start_saying(text, caption)
        else:
            self.say_button.setEnabled(True)

    def on_say_clicked(self) -> None:
        text = self.text_edit.text().strip()
        caption = self.caption_edit.text().strip()
        if not text:
            self.status_label.setText("请先输入日语台词。")
            return
        if self.pending is not None or self.busy:
            return
        if not self.ready:
            self.pending = (text, caption)
            self.say_button.setEnabled(False)
            self.status_label.setText("TTS 还在加载；就绪后会朗读这条。")
            return
        self.start_saying(text, caption)

    def start_saying(self, text: str, caption: str) -> None:
        if self.busy:
            return
        self.busy = True
        self.say_button.setEnabled(False)
        self.status_label.setText("MeanFlow4 生成中…")
        try:
            RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            req_id = self.client.say(text, caption, TTS_WAV)
            log_event(f"sent {req_id} chars={len(text)} caption_chars={len(caption)}")
        except Exception as exc:
            self.busy = False
            self.say_button.setEnabled(True)
            self.status_label.setText(f"无法提交 TTS：{exc}")
            log_event(f"TTS submit exception: {type(exc).__name__}: {exc}")

    def on_tts_result(self, msg: dict) -> None:
        path = Path(msg.get("path", str(TTS_WAV)))
        try:
            data, sr = sf.read(str(path), dtype="float32", always_2d=False)
            if data.ndim > 1:
                mono = data.mean(axis=1)
                playback = data
            else:
                mono = data
                playback = data
            self.audio = np.ascontiguousarray(playback, dtype=np.float32)
            self.audio_sr = int(sr)
            self.envelope, self.envelope_step = self.make_envelope(mono, sr)
            self.play_duration = float(len(mono) / sr)
            self.play_start = time.perf_counter()
            try:
                sd.stop()
                sd.play(self.audio, samplerate=self.audio_sr, blocking=False)
                playback_note = ""
            except Exception as exc:
                playback_note = f"；音频设备失败：{type(exc).__name__}: {exc}"
                log_event(f"sounddevice playback failed: {type(exc).__name__}: {exc}")
            self.playing = True
            self.canvas.start_talk()
            self.status_label.setText(
                f"正在说话… {self.play_duration:.1f}s（生成 {float(msg.get('elapsed', 0)):.2f}s）{playback_note}"
            )
            log_event(
                f"TTS result id={msg.get('id')} duration={self.play_duration:.3f} "
                f"elapsed={msg.get('elapsed')} env_frames={len(self.envelope)} "
                f"env_max={float(self.envelope.max()) if len(self.envelope) else 0:.3f}"
            )
        except Exception as exc:
            self.busy = False
            self.say_button.setEnabled(True)
            self.status_label.setText(f"读取合成结果失败：{exc}")
            log_event(f"TTS result handling failed: {type(exc).__name__}: {exc}")

    @staticmethod
    def make_envelope(mono: np.ndarray, sr: int, step_seconds: float = 0.025) -> tuple[np.ndarray, float]:
        hop = max(1, int(round(sr * step_seconds)))
        count = int(math.ceil(len(mono) / hop))
        if count <= 0:
            return np.zeros(1, dtype=np.float32), step_seconds
        padded = np.zeros(count * hop, dtype=np.float32)
        padded[: len(mono)] = mono
        frames = padded.reshape(count, hop)
        rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
        ref = float(np.percentile(rms, 95))
        if ref < 1e-5:
            return np.zeros(count, dtype=np.float32), hop / sr
        normalized = np.clip((rms / ref - 0.035) / 0.82, 0.0, 1.0) ** 0.75
        smoothed = np.empty_like(normalized, dtype=np.float32)
        level = 0.0
        for i, value in enumerate(normalized):
            coeff = 0.68 if value > level else 0.25
            level += coeff * (float(value) - level)
            smoothed[i] = level
        return smoothed, hop / sr

    def on_tick(self) -> None:
        if not self.playing:
            return
        t = time.perf_counter() - self.play_start
        idx = int(t / self.envelope_step)
        if self.envelope is not None and idx < len(self.envelope):
            self.canvas.mouth = float(self.envelope[idx])
        else:
            self.canvas.mouth = 0.0
        if t >= self.play_duration + 0.07:
            self.playing = False
            self.canvas.mouth = 0.0
            try:
                sd.stop()
            except Exception:
                pass
            self.canvas.stop_talk()
            self.busy = False
            self.say_button.setEnabled(True)
            self.status_label.setText("MeanFlow4 已就绪 · 继续说点什么吧")
            log_event("playback finished; busy=false")
            if self.pending is not None:
                pending, self.pending = self.pending, None
                self.start_saying(*pending)

    def on_tts_error(self, message: str) -> None:
        self.busy = False
        self.say_button.setEnabled(self.ready and not self.playing)
        self.status_label.setText(f"TTS 错误：{message[:140]}")

    def on_worker_exited(self, code: int) -> None:
        log_event(f"worker exited code={code}")
        if self.isVisible():
            self.ready = False
            if not self.playing:
                self.say_button.setEnabled(False)
                self.status_label.setText(f"TTS 进程已退出（{code}）；请查看 runtime/tts_worker.log")

    def closeEvent(self, event) -> None:  # noqa: N802
        log_event("closing pet window")
        self.tick_timer.stop()
        try:
            sd.stop()
        except Exception:
            pass
        try:
            self.client.stop()
        except Exception:
            pass
        super().closeEvent(event)


class ChatInputEdit(QPlainTextEdit):
    submitRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # Qt draws QPlainTextEdit's native caret white regardless of the
        # stylesheet.  Hide it and paint our own nixie-orange caret instead.
        self.setCursorWidth(0)
        self._caret_visible = True
        self._caret_timer = QTimer(self)
        self._caret_timer.setInterval(500)
        self._caret_timer.timeout.connect(self._blink_caret)
        self.cursorPositionChanged.connect(self._wake_caret)

    def _blink_caret(self) -> None:
        self._caret_visible = not self._caret_visible
        self.viewport().update()

    def _wake_caret(self) -> None:
        self._caret_visible = True
        self.viewport().update()

    def focusInEvent(self, event) -> None:  # noqa: N802
        super().focusInEvent(event)
        self._caret_visible = True
        self._caret_timer.start()
        self.viewport().update()

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self._caret_timer.stop()
        self._caret_visible = False
        self.viewport().update()
        super().focusOutEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self.hasFocus() or not self._caret_visible:
            return
        rect = self.cursorRect()
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(QRectF(rect.left(), rect.top(), 2.0, rect.height()), QColor("#E87A24"))

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submitRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class InputPanel(QDialog):
    """Frameless terminal-style input: Enter sends, Shift+Enter newline, Esc closes."""

    submitted = Signal(str)
    HEADER_H = 31

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        header_text: str = "AMADEUS // MESSAGE INPUT",
        placeholder: str = "",
    ) -> None:
        super().__init__(parent)
        self.header_text = header_text
        self.setWindowTitle("AMADEUS // MESSAGE INPUT")
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(False)
        self.setFixedSize(300, 120)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, self.HEADER_H + 1, 15, 13)
        layout.setSpacing(0)
        input_row = QHBoxLayout()
        input_row.setContentsMargins(0, 0, 0, 0)
        input_row.setSpacing(8)
        self.prompt = QLabel(">", self)
        prompt_font = QFont("Consolas")
        prompt_font.setPixelSize(14)
        prompt_font.setWeight(QFont.Weight.Bold)
        self.prompt.setFont(prompt_font)
        self.prompt.setStyleSheet("color: #E87A24; background: transparent; padding-top: 1px;")
        self.prompt.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.editor = ChatInputEdit(self)
        self.editor.setFixedHeight(72)
        palette = self.editor.palette()
        palette.setColor(QPalette.ColorRole.Text, QColor("#D6965C"))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#6E5641"))
        self.editor.setPalette(palette)
        self.editor.setStyleSheet(
            """
            QPlainTextEdit {
                background: transparent;
                color: #D6965C;
                border: none;
                padding: 0px;
                font-size: 14px;
                selection-background-color: rgba(232, 122, 36, 85);
                selection-color: #FFF1DC;
            }
            """
        )
        if placeholder:
            self.editor.setPlaceholderText(placeholder)
        input_row.addWidget(self.prompt)
        input_row.addWidget(self.editor, 1)
        layout.addLayout(input_row)
        self.editor.submitRequested.connect(self._submit)

        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(50)
        self._pulse_timer.timeout.connect(self.update)

    @staticmethod
    def _chamfer_path(x: float, y: float, w: float, h: float, cut: float) -> QPainterPath:
        path = QPainterPath()
        path.moveTo(x, y)
        path.lineTo(x + w - cut, y)
        path.lineTo(x + w, y + cut)
        path.lineTo(x + w, y + h)
        path.lineTo(x + cut, y + h)
        path.lineTo(x, y + h - cut)
        path.closeSubpath()
        return path

    def showEvent(self, event) -> None:  # noqa: N802
        self._pulse_timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._pulse_timer.stop()
        super().hideEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w, h = float(self.width()), float(self.height())
        cut = 11.0
        body = self._chamfer_path(1.5, 1.5, w - 3.0, h - 3.0, cut)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(232, 122, 36, 50), 4.0))
        p.drawPath(body)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(18, 17, 16, 238))
        p.drawPath(body)
        p.setBrush(QColor("#c83232"))
        p.drawRect(QRectF(1.5, 1.5, 3.0, (h - 3.0) - cut))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(232, 122, 36, 195), 1.0))
        p.drawPath(body)

        breath = 0.5 + 0.5 * math.sin(time.monotonic() * 2.0 * math.pi / 2.2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(232, 122, 36, int(10 + 46 * breath)))
        p.drawEllipse(QPointF(14.0, 15.5), 6.0, 6.0)
        p.setBrush(QColor(232, 122, 36, int(102 + 153 * breath)))
        p.drawEllipse(QPointF(14.0, 15.5), 3.0 * (0.85 + 0.15 * breath), 3.0 * (0.85 + 0.15 * breath))
        font = QFont("Consolas")
        font.setPixelSize(10)
        font.setWeight(QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        p.setFont(font)
        p.setPen(QColor(232, 122, 36, 230))
        p.drawText(
            QRectF(24.0, 4.0, w - 36.0, 22.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self.header_text,
        )
        p.setPen(QPen(QColor(232, 122, 36, 56), 1.0))
        p.drawLine(QPointF(13.0, self.HEADER_H - 0.5), QPointF(w - 13.0, self.HEADER_H - 0.5))
        p.end()

    def _submit(self) -> None:
        text = self.editor.toPlainText().strip()
        if not text:
            self.editor.setFocus()
            return
        self.submitted.emit(text)
        self.accept()

    def focus_editor(self) -> None:
        self.editor.setFocus(Qt.FocusReason.OtherFocusReason)


class EmbeddingConfigDialog(QDialog):
    """Optional OpenAI-compatible Embedding service settings."""

    def __init__(self, settings: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._existing_key = str(settings.get("embedding_api_key", "") or "").strip()
        self._result: dict | None = None
        self.setWindowTitle("Embedding API 设置")
        self.setModal(True)
        self.setMinimumWidth(620)
        self.setStyleSheet(
            """
            QDialog { background-color: #121110; color: #F7C686; }
            QLabel { color: #D6965C; }
            QLabel#memoryTitle {
                color: #E87A24; font-family: Consolas; font-size: 14px;
                font-weight: 700; letter-spacing: 1px;
            }
            QLabel#memoryStatus { color: #9a8066; }
            QLineEdit, QDoubleSpinBox {
                background-color: #0e0d0c; color: #F7C686;
                border: 1px solid #4a3520; border-radius: 3px; padding: 5px 7px;
                selection-background-color: #5a3215; selection-color: #FFF1DC;
            }
            QLineEdit:disabled { color: #7d6954; }
            QCheckBox { color: #F7C686; spacing: 8px; padding: 3px; }
            QPushButton {
                background-color: #2a1c10; color: #F7C686;
                border: 1px solid #8a5422; padding: 6px 14px; border-radius: 3px;
            }
            QPushButton:hover { border-color: #E87A24; background-color: #382414; }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(9)
        title = QLabel("AMADEUS // EMBEDDING BACKEND")
        title.setObjectName("memoryTitle")
        layout.addWidget(title)
        intro = QLabel(
            "向量语义检索是可选的混合召回增强：用 OpenAI 兼容的 /embeddings 接口为记忆和查询生成向量，"
            "与原有的 FTS5 子串召回并行；服务不可用时自动只用关键词检索。DeepSeek 本身不提供 Embedding，"
            "需要单独的服务和 API Key（本地 Ollama 等 localhost 服务可留空）。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.enabled_check = QCheckBox("启用向量语义检索")
        self.enabled_check.setChecked(bool(settings.get("embedding_enabled", False)))
        layout.addWidget(self.enabled_check)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self.base_edit = QLineEdit(str(settings.get("embedding_base_url", "")))
        self.base_edit.setToolTip("通常以 /v1 结尾；程序会请求 {Base URL}/embeddings")
        self.model_edit = QLineEdit(str(settings.get("embedding_model", "")))
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        if self._existing_key:
            self.key_edit.setPlaceholderText("已配置；留空保持不变")
        else:
            self.key_edit.setPlaceholderText("尚未配置；本地服务可留空")
        self.clear_key_check = QCheckBox("清除已保存的 Embedding API Key")
        self.clear_key_check.setVisible(bool(self._existing_key))
        self.clear_key_check.toggled.connect(
            lambda checked: self.key_edit.setEnabled(not checked)
        )
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(0.5, 30.0)
        self.timeout_spin.setDecimals(1)
        self.timeout_spin.setSingleStep(0.5)
        self.timeout_spin.setSuffix(" 秒")
        self.timeout_spin.setLocale(
            QLocale(QLocale.Language.English, QLocale.Country.UnitedStates)
        )
        self.timeout_spin.setValue(float(settings.get("embedding_timeout_seconds", 3.0)))
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(0.0, 1.0)
        self.threshold_spin.setDecimals(2)
        self.threshold_spin.setSingleStep(0.01)
        self.threshold_spin.setLocale(
            QLocale(QLocale.Language.English, QLocale.Country.UnitedStates)
        )
        self.threshold_spin.setValue(
            float(
                settings.get(
                    "embedding_min_similarity", DEFAULT_EMBEDDING_MIN_SIMILARITY
                )
            )
        )
        form.addRow("服务 Base URL", self.base_edit)
        form.addRow("Embedding 模型", self.model_edit)
        form.addRow("Embedding API Key", self.key_edit)
        form.addRow("", self.clear_key_check)
        form.addRow("请求超时", self.timeout_spin)
        form.addRow("语义相似度门槛", self.threshold_spin)
        layout.addLayout(form)
        note = QLabel(
            "门槛用于过滤语义上的低相关回忆；越小召回越多、也越容易混入无关内容。"
            "bge-m3 可先保持 0.40，再按真实记忆调整。Key 只保存在本机 config.json（明文），"
            "不要分享该文件；Base URL 与 Key 填写错误时，对话会自动退回关键词检索。"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        footer = QHBoxLayout()
        self.status = QLabel("")
        self.status.setObjectName("memoryStatus")
        save = QPushButton("保存并应用")
        save.clicked.connect(self._accept_settings)
        footer.addWidget(self.status, 1)
        footer.addWidget(save)
        layout.addLayout(footer)

    def _accept_settings(self) -> None:
        base_url = self.base_edit.text().strip()
        model = self.model_edit.text().strip()
        if not is_valid_http_url(base_url):
            QMessageBox.warning(self, "Embedding 设置", "请填写有效的 http(s) Base URL。")
            self.base_edit.setFocus()
            return
        if not model:
            QMessageBox.warning(self, "Embedding 设置", "Embedding 模型名称不能为空。")
            self.model_edit.setFocus()
            return
        if self.clear_key_check.isChecked():
            key = ""
        else:
            key = self.key_edit.text().strip() or self._existing_key
        if self.enabled_check.isChecked() and not key and not is_loopback_url(base_url):
            QMessageBox.warning(
                self,
                "Embedding 设置",
                "云端 Embedding 服务需要一个单独的 API Key；本地 localhost 服务可留空。",
            )
            self.key_edit.setFocus()
            return
        self._result = {
            "embedding_enabled": self.enabled_check.isChecked(),
            "embedding_api_key": key,
            "embedding_base_url": base_url,
            "embedding_model": model,
            "embedding_timeout_seconds": round(self.timeout_spin.value(), 2),
            "embedding_min_similarity": round(self.threshold_spin.value(), 2),
        }
        self.accept()

    def values(self) -> dict | None:
        return dict(self._result) if self._result is not None else None


class MemoryBookDialog(QDialog):
    """Small audit/edit window for the local long-term memory database."""

    def __init__(self, store: MemoryStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Amadeus 记忆簿")
        self.setModal(True)
        self.resize(640, 600)
        self.setMinimumSize(540, 480)
        self.setStyleSheet(
            """
            QDialog { background-color: #121110; color: #F7C686; }
            QLabel { color: #D6965C; }
            QLabel#memoryTitle {
                color: #E87A24; font-family: Consolas; font-size: 14px;
                font-weight: 700; letter-spacing: 1px;
            }
            QLabel#memoryStatus { color: #9a8066; }
            QTabWidget::pane {
                border: 1px solid #5a4328; background-color: #161411; top: -1px;
            }
            QTabBar::tab {
                background-color: #1b1814; color: #D6965C;
                padding: 7px 14px; border: 1px solid #3b2b1b;
            }
            QTabBar::tab:selected {
                color: #F7C686; border-color: #E87A24; background-color: #2a1c10;
            }
            QPlainTextEdit, QListWidget {
                background-color: #0e0d0c; color: #F7C686;
                border: 1px solid #4a3520; border-radius: 3px; padding: 4px;
                selection-background-color: #5a3215; selection-color: #FFF1DC;
            }
            QPushButton {
                background-color: #2a1c10; color: #F7C686;
                border: 1px solid #8a5422; padding: 6px 14px; border-radius: 3px;
            }
            QPushButton:hover { border-color: #E87A24; background-color: #382414; }
            QPushButton:pressed { background-color: #1b130c; }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        title = QLabel("AMADEUS // MEMORY ARCHIVE")
        title.setObjectName("memoryTitle")
        layout.addWidget(title)
        subtitle = QLabel(
            "核心画像用于每次新会话的背景；情景记忆由后台整理，并只在需要时检索。"
        )
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_core_tab(), "核心画像")
        self.tabs.addTab(self._build_memory_tab(), "情景记忆")
        layout.addWidget(self.tabs, 1)
        self.refresh_memories()

    def _build_core_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(5)
        intro = QLabel(
            "这五个槽位有固定字数上限，直接编辑后保存即可。改动不会打断当前会话，"
            "下一次新会话开始时才会载入新画像。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        slots = self.store.core_slots()
        self.core_edits: dict[str, QPlainTextEdit] = {}
        for slot, limit in CORE_SLOT_LIMITS.items():
            label = QLabel(
                f"{CORE_SLOT_LABELS[slot]}  //  {slot}  ·  {limit} 字以内"
            )
            layout.addWidget(label)
            edit = QPlainTextEdit()
            edit.setPlainText(slots.get(slot, ""))
            edit.setFixedHeight(52 if limit <= 120 else 66)
            edit.setTabChangesFocus(True)
            self.core_edits[slot] = edit
            layout.addWidget(edit)
        footer = QHBoxLayout()
        self.core_status = QLabel("")
        self.core_status.setObjectName("memoryStatus")
        self.core_status.setWordWrap(True)
        save = QPushButton("保存核心画像")
        save.clicked.connect(self.save_core)
        footer.addWidget(self.core_status, 1)
        footer.addWidget(save)
        layout.addLayout(footer)
        return page

    def _build_memory_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
        self.memory_count_label = QLabel("")
        self.memory_count_label.setWordWrap(True)
        layout.addWidget(self.memory_count_label)
        self.memory_list = QListWidget()
        self.memory_list.setWordWrap(True)
        self.memory_list.setSpacing(3)
        layout.addWidget(self.memory_list, 1)
        footer = QHBoxLayout()
        self.memory_status = QLabel("")
        self.memory_status.setObjectName("memoryStatus")
        self.memory_status.setWordWrap(True)
        forget = QPushButton("让红莉栖忘掉选中项")
        forget.clicked.connect(self.forget_selected)
        footer.addWidget(self.memory_status, 1)
        footer.addWidget(forget)
        layout.addLayout(footer)
        return page

    def refresh_memories(self) -> None:
        self.memory_list.clear()
        memories = self.store.active_memories(limit=500)
        for memory in memories:
            try:
                day = datetime.fromtimestamp(int(memory["created_at"])).strftime(
                    "%Y-%m-%d"
                )
            except (OverflowError, OSError, ValueError):
                day = "?"
            item = QListWidgetItem(
                f"{day}  ·  {memory['kind']}\n{memory['summary']}"
            )
            item.setData(Qt.ItemDataRole.UserRole, int(memory["id"]))
            if memory.get("entities"):
                item.setToolTip(f"关键词：{memory['entities']}")
            self.memory_list.addItem(item)
        if not memories:
            placeholder = QListWidgetItem("还没有情景记忆。聊过并空闲整理后，会出现在这里。")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self.memory_list.addItem(placeholder)
        counts = self.store.memory_counts()
        count_text = (
            f"有效 {counts['active']} 条 · 已被新事实替代 {counts['superseded']} 条 · "
            f"已归档 {counts['archived']} 条"
        )
        try:
            stats = self.store.embedding_stats()
            if stats.get("enabled"):
                count_text += (
                    f"\n向量索引 {stats.get('embedded', 0)}/{stats.get('active', 0)}"
                    f" · 模型 {stats.get('model')}"
                )
            else:
                count_text += "\n向量语义检索未启用（当前为 FTS5 关键词检索）"
        except Exception as exc:
            count_text += f"\n向量索引状态读取失败：{type(exc).__name__}"
        self.memory_count_label.setText(count_text)

    def save_core(self) -> None:
        normalized: dict[str, str] = {}
        for slot, edit in self.core_edits.items():
            text = normalize_text(edit.toPlainText())
            limit = CORE_SLOT_LIMITS[slot]
            if len(text) > limit:
                QMessageBox.warning(
                    self,
                    "Amadeus 记忆簿",
                    f"「{CORE_SLOT_LABELS[slot]}」超过 {limit} 字，请先精简。",
                )
                edit.setFocus()
                return
            normalized[slot] = text
        try:
            for slot, text in normalized.items():
                self.store.set_core_slot(slot, text)
                self.core_edits[slot].setPlainText(text)
        except Exception as exc:
            QMessageBox.warning(
                self, "Amadeus 记忆簿", f"保存失败：{type(exc).__name__}: {exc}"
            )
            return
        self.core_status.setText("已保存。下一次新会话开始时生效。")

    def forget_selected(self) -> None:
        item = self.memory_list.currentItem()
        if item is None or item.data(Qt.ItemDataRole.UserRole) is None:
            self.memory_status.setText("先在列表里选中一条记忆。")
            return
        answer = QMessageBox.question(
            self,
            "忘却记忆",
            "确定让红莉栖忘掉这条记忆吗？\n\n删除后不会再参与检索，此操作不可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        memory_id = int(item.data(Qt.ItemDataRole.UserRole))
        try:
            deleted = self.store.delete_memory(memory_id)
        except Exception as exc:
            self.memory_status.setText(f"删除失败：{type(exc).__name__}")
            return
        self.refresh_memories()
        self.memory_status.setText("已忘却这条记忆。" if deleted else "这条记忆已不存在。")


class PetWindow(QWidget):
    """Conversational pet UI: speech bubble above L2D, no debug control bar."""

    def __init__(
        self,
        tts_model: str,
        greet: bool,
        canvas: Live2DCanvas,
        window_size: tuple[int, int] = (360, 265),
        canvas_height: int = 131,
    ) -> None:
        super().__init__()
        self.allow_greeting = greet
        self.settings = load_config()
        self.ready = False
        self.busy = False
        self.playing = False
        self.chat_busy = False
        self.agent_busy = False
        self.agent_controller: AgentController | None = None
        self._agent_tool_box: dict | None = None
        self._agent_ui_started = False
        self._current_agent_goal = ""
        self._agent_confirmation_dialog: AgentConfirmationDialog | None = None
        self._agent_trace_dialog: AgentTraceDialog | None = None
        self._agent_browser_session: BrowserSession | None = None
        self._agent_step_summary = ""
        self.greeted = False
        self._closing = False
        self._allow_quit = False
        self._tray_icon: QSystemTrayIcon | None = None
        self._tray_menu: QMenu | None = None
        self._tray_toggle_action: QAction | None = None
        self._tray_autostart_action: QAction | None = None
        self._tray_agent_stop_action: QAction | None = None
        self.pending_reply: tuple[str, str, str, str] | None = None
        self.speech_chunks: list[str] = []
        self.speech_chunk_index = 0
        self.speech_tone = "平静"
        self.speech_motion = "Talk"
        self.pending_motion = "Talk"
        self.play_start = 0.0
        self.play_duration = 0.0
        self.envelope: np.ndarray | None = None
        self.envelope_step = 0.025
        self.audio_sr = 48000
        self._sd_stream = None
        self.output_latency = 0.0
        self.input_panel: InputPanel | None = None
        self.last_reply = ""
        self.bubble_linger_ms = 3500
        self._bubble_linger_override_ms: int | None = None
        self._document_bubble: DocumentBubble | None = None
        self._current_document_context: dict[str, str] | None = None
        self._feishu_tasks: list[dict] = []
        self._feishu_tasks_synced_at = ""
        self._feishu_tasks_stale = False
        task_cache = load_task_cache(WORKSPACE_DIR)
        self._feishu_tasks = list(task_cache.get("tasks") or [])
        self._feishu_tasks_synced_at = str(task_cache.get("synced_at") or "")
        self._last_user_foreground: dict | None = None
        self._screen_observation: dict | None = None
        self._last_screen_attempt = 0.0
        self._last_proactive_activity = ""
        self._last_proactive_at = 0.0
        self._last_proactive_reply = ""
        self._proactive_pending_activity = ""
        self._proactive_in_flight = False
        self.typing_mode = False
        self.typing_full_text = ""
        self.typing_revealed = 0
        self.speech_display_spans: list[tuple[int, int]] = []
        self._work_reminders: list[dict] = []
        self._work_reminder_cooldown_until = 0.0
        self.work_watch: FeishuWatchLoop | None = None

        self.setWindowTitle("Amadeus Desktop Pet")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(*window_size)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        bubble_height = max(1, int(window_size[1]) - int(canvas_height))
        self.bubble_area = QWidget(self)
        self.bubble_area.setFixedHeight(bubble_height)
        self.bubble_area.setStyleSheet("background: transparent;")
        root_layout.addWidget(self.bubble_area)

        self.canvas = canvas
        self.canvas.setParent(self)
        self.canvas.setFixedHeight(int(canvas_height))
        root_layout.addWidget(self.canvas)

        self.bubble_width = max(180, int(window_size[0]) - 14)
        self.bubble_bottom = max(60, int(bubble_height) - 4)
        self.bubble_top_margin = 7
        self.bubble = SpeechBubble(self)
        self.bubble.setFixedWidth(self.bubble_width)
        self.bubble.hide()
        self.bubble.raise_()

        self.canvas.doubleClicked.connect(self.open_input_panel)
        self.canvas.rightClicked.connect(self.show_context_menu)

        self.tts = TtsClient(tts_model, self)
        self.tts.loading.connect(self.on_worker_loading)
        self.tts.ready.connect(self.on_worker_ready)
        self.tts.result.connect(self.on_tts_result)
        self.tts.error.connect(self.on_tts_error)
        self.tts.workerExited.connect(self.on_worker_exited)
        self._work_reminder_timer = QTimer(self)
        self._work_reminder_timer.setInterval(1500)
        self._work_reminder_timer.timeout.connect(self._drain_work_reminders)
        self._work_reminder_timer.start()

        self.memory_store: MemoryStore | None = None
        self.embedding_backfill_worker: EmbeddingBackfillWorker | None = None
        self._catchup_turn_cutoff = 0
        try:
            self.memory_store = MemoryStore(MEMORY_DB)
            embedder = build_embedder_from_config(self.settings)
            self.memory_store.configure_embedding(
                embedder,
                min_similarity=float(
                    self.settings.get(
                        "embedding_min_similarity", DEFAULT_EMBEDDING_MIN_SIMILARITY
                    )
                ),
            )
            self._catchup_turn_cutoff = self.memory_store.latest_turn_id()
            archived = self.memory_store.maybe_archive_low_value()
            counts = self.memory_store.memory_counts()
            log_event(
                f"memory store ready path={MEMORY_DB} active={counts['active']} "
                f"superseded={counts['superseded']} archived={counts['archived']} "
                f"newly_archived={archived} pending={self.memory_store.unconsolidated_count()} "
                f"embedding_model={embedder.model_id if embedder is not None else 'disabled'}"
            )
        except Exception as exc:
            log_event(f"memory store unavailable: {type(exc).__name__}: {exc}")
        self.memory_consolidator = (
            MemoryConsolidator(self.memory_store, self)
            if self.memory_store is not None
            else None
        )
        if self.memory_consolidator is not None:
            self.memory_consolidator.started.connect(self.on_memory_consolidation_started)
            self.memory_consolidator.succeeded.connect(self.on_memory_consolidation_succeeded)
            self.memory_consolidator.failed.connect(self.on_memory_consolidation_failed)
        if self.memory_store is not None:
            self.embedding_backfill_worker = EmbeddingBackfillWorker(
                self.memory_store, self
            )
            self.embedding_backfill_worker.started.connect(
                self.on_embedding_backfill_started
            )
            self.embedding_backfill_worker.completed.connect(
                self.on_embedding_backfill_completed
            )

        self.deepseek = DeepSeekClient(self, self.memory_store)
        self.deepseek.activity_context_provider = self.last_user_foreground_snapshot
        self.deepseek.pc_task_runner = self.run_pc_task_from_chat
        self.deepseek.started.connect(self.on_ds_started)
        self.deepseek.succeeded.connect(self.on_ds_reply)
        self.deepseek.failed.connect(self.on_ds_failed)
        self.deepseek.memoryLookupStarted.connect(self.on_memory_lookup_started)
        self.deepseek.webLookupStarted.connect(self.on_web_lookup_started)
        self.deepseek.activityLookupStarted.connect(self.on_activity_lookup_started)
        self.document_qa_worker = DocumentQaWorker(WORKSPACE_DIR, self)
        self.document_qa_worker.started.connect(self.on_document_qa_started)
        self.document_qa_worker.succeeded.connect(self.on_document_qa_succeeded)
        self.document_qa_worker.failed.connect(self.on_document_qa_failed)
        self.screen_awareness_worker = ScreenAwarenessWorker(self)
        self.screen_awareness_worker.started.connect(self.on_screen_awareness_started)
        self.screen_awareness_worker.succeeded.connect(
            self.on_screen_awareness_succeeded
        )
        self.screen_awareness_worker.failed.connect(self.on_screen_awareness_failed)
        self.feishu_task_worker = FeishuTaskWorker(
            WORKSPACE_DIR, log_fn=log_event, parent=self
        )
        self.feishu_task_worker.started.connect(self.on_feishu_tasks_started)
        self.feishu_task_worker.succeeded.connect(self.on_feishu_tasks_succeeded)
        self.feishu_task_worker.failed.connect(self.on_feishu_tasks_failed)
        log_event(
            f"feishu task cache loaded count={len(self._feishu_tasks)} "
            f"mine={sum(1 for t in self._feishu_tasks if t.get('is_mine', True))}"
        )

        self.memory_idle_timer = QTimer(self)
        self.memory_idle_timer.setSingleShot(True)
        self.memory_idle_timer.setInterval(MEMORY_IDLE_SECONDS * 1000)
        self.memory_idle_timer.timeout.connect(
            lambda: self.request_memory_consolidation("idle")
        )
        self.memory_retry_timer = QTimer(self)
        self.memory_retry_timer.setSingleShot(True)
        self.memory_retry_timer.setInterval(MEMORY_RETRY_INTERVAL_MS)
        self.memory_retry_timer.timeout.connect(
            lambda: self.request_memory_consolidation("retry")
        )
        self._screen_awareness_timer = QTimer(self)
        self._screen_awareness_timer.setInterval(30_000)
        self._screen_awareness_timer.timeout.connect(self._screen_awareness_tick)
        self._user_foreground_timer = QTimer(self)
        self._user_foreground_timer.setInterval(1000)
        self._user_foreground_timer.timeout.connect(self._sample_user_foreground)
        self._user_foreground_timer.start()
        QTimer.singleShot(0, self._sample_user_foreground)

        self.tick_timer = QTimer(self)
        self.tick_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.tick_timer.setInterval(16)
        self.tick_timer.timeout.connect(self.on_tick)
        self.tick_timer.start()
        self.bubble_timer = QTimer(self)
        self.bubble_timer.setSingleShot(True)
        self.bubble_timer.timeout.connect(self.hide_bubble)

        memory_ready = (
            self.memory_store is not None
            and self.settings.get("memory_enabled", True) is True
        )
        if memory_ready:
            loaded = self.deepseek.restore_history()
            log_event(f"memory restored recent_history_messages={loaded}")
            self.memory_idle_timer.start()
            QTimer.singleShot(MEMORY_STARTUP_DELAY_MS, self.startup_memory_consolidation)

        self.move_to_login_screen()
        log_event(
            f"PetWindow constructed; model_json={canvas.model_json}; tts_model={tts_model}; "
            f"greet={greet}; api_key_configured={bool(str(self.settings.get('api_key', '')).strip())} "
            f"thinking={self.settings.get('thinking_level')} "
            f"reply_language={self.settings.get('reply_language', 'ja')} "
            f"memory_enabled={self.settings.get('memory_enabled', True)} "
            f"web_search_enabled={self.settings.get('web_search_enabled', True)}"
        )

    def move_to_login_screen(self) -> None:
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if screen is None:
            return
        g = screen.availableGeometry()
        self.move(g.right() - self.width() - 36, g.bottom() - self.height() - 24)

    def setup_tray_icon(self) -> bool:
        """Create the tray icon and keep it alive while the window is hidden."""
        if self._tray_icon is not None:
            return True
        if not QSystemTrayIcon.isSystemTrayAvailable():
            log_event("system tray unavailable")
            return False
        icon = self.windowIcon()
        if icon.isNull():
            icon = QIcon(str(APP_ICON))
        if icon.isNull():
            log_event(f"system tray icon missing path={APP_ICON}")
            return False
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip("Amadeus Desktop Pet · 点击显示/隐藏")
        tray.activated.connect(self.on_tray_activated)
        self._tray_menu = self.build_tray_menu()
        tray.setContextMenu(self._tray_menu)
        tray.show()
        self._tray_icon = tray
        self._refresh_tray_menu()
        log_event("system tray icon ready")
        return True

    def build_tray_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setStyleSheet(PET_MENU_STYLE)
        toggle_action = QAction("隐藏桌宠", menu)
        toggle_action.triggered.connect(self.toggle_from_tray)
        menu.addAction(toggle_action)
        stop_action = QAction("停止当前电脑任务", menu)
        stop_action.triggered.connect(self.request_agent_stop)
        stop_action.setVisible(False)
        menu.addAction(stop_action)
        menu.addSeparator()
        autostart_action = QAction("开机自动启动", menu)
        autostart_action.setCheckable(True)
        autostart_action.setChecked(autostart.is_enabled())
        autostart_action.triggered.connect(self.set_autostart_enabled)
        menu.addAction(autostart_action)
        menu.addSeparator()
        quit_action = QAction("退出", menu)
        quit_action.triggered.connect(self.quit_application)
        menu.addAction(quit_action)
        menu.aboutToShow.connect(self._refresh_tray_menu)
        self._tray_toggle_action = toggle_action
        self._tray_agent_stop_action = stop_action
        self._tray_autostart_action = autostart_action
        return menu

    def _refresh_tray_menu(self) -> None:
        if self._tray_toggle_action is not None:
            self._tray_toggle_action.setText(
                "隐藏桌宠" if self.isVisible() else "显示桌宠"
            )
        if self._tray_autostart_action is not None:
            self._tray_autostart_action.setChecked(autostart.is_enabled())
        if self._tray_agent_stop_action is not None:
            self._tray_agent_stop_action.setVisible(bool(self.agent_busy))
            self._tray_agent_stop_action.setEnabled(bool(self.agent_busy))

    def on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_from_tray()

    def toggle_from_tray(self) -> None:
        if self.isVisible():
            self.hide_to_tray()
        else:
            self.show_from_tray()

    def hide_to_tray(self) -> bool:
        if self._tray_icon is None:
            self.show_bubble("系统托盘当前不可用。", 3000)
            log_event("hide to tray skipped: tray unavailable")
            return False
        if self.input_panel is not None:
            try:
                self.input_panel.close()
            except Exception:
                pass
        if self.bubble.isVisible():
            self.hide_bubble()
        self.hide()
        self._tray_icon.show()
        self._refresh_tray_menu()
        log_event("pet hidden to tray")
        return True

    def show_from_tray(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.canvas.setFocus()
        self._refresh_tray_menu()
        log_event("pet restored from tray")

    def set_autostart_enabled(self, enabled: bool) -> None:
        value = bool(enabled)
        ok, message = autostart.set_enabled(value)
        if ok:
            self.show_bubble(
                "已开启开机自动启动。" if value else "已关闭开机自动启动。",
                3000,
            )
            log_event(f"autostart enabled={value}")
        else:
            self.show_bubble(f"开机启动设置失败：{message}", 5000)
            log_event(f"autostart failed: {message}")
        if self._tray_autostart_action is not None:
            self._tray_autostart_action.setChecked(autostart.is_enabled())

    def quit_application(self) -> None:
        self._allow_quit = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        panel = self.input_panel
        if panel is not None and panel.isVisible():
            delta = event.pos() - event.oldPos()
            if not delta.isNull():
                panel.move(panel.x() + delta.x(), panel.y() + delta.y())

    def show_bubble(
        self,
        text: str,
        hide_after_ms: int | None = None,
        *,
        html: str | None = None,
        allow_during_agent: bool = False,
    ) -> None:
        # While a desktop task is running, the chat bubble belongs exclusively
        # to step summaries.  Other UI notices (blocked input, menu toggles,
        # settings confirmations, etc.) must not stop its timer or overwrite it.
        if getattr(self, "agent_busy", False) and not allow_during_agent:
            return
        text = (text or "").strip()
        self.bubble_timer.stop()
        self.typing_mode = False
        if not text:
            self.hide_bubble()
            return
        self._bubble_linger_override_ms = int(hide_after_ms) if html and hide_after_ms else None
        if html is not None:
            self.bubble.set_html_content(html, text)
            self.bubble.setToolTip("滚轮滚动 · 可选中文字")
        else:
            self.bubble.set_base_text(text, reset_blink=True)
            self.bubble.setToolTip(text)
        self.bubble.show()
        self._fit_bubble_height()
        self.bubble.animate_in(QPoint(self.bubble.x(), self.bubble.y()))
        if hide_after_ms is not None and hide_after_ms > 0:
            self.bubble_timer.start(int(hide_after_ms))

    def _ensure_document_bubble(self) -> DocumentBubble:
        if self._document_bubble is None:
            bubble = DocumentBubble(self)
            bubble.closed.connect(self.hide_document_bubble)
            bubble.askRequested.connect(self.on_document_ask_requested)
            self._document_bubble = bubble
        return self._document_bubble

    def _show_document_bubble(self, html_text: str, plain_text: str) -> None:
        """Show a large, centered, scrollable document card (tool window)."""
        bubble = self._ensure_document_bubble()
        screen = QApplication.screenAt(QCursor.pos()) or self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        bounds = screen.availableGeometry()
        width = max(560, min(860, int(bounds.width() * 0.56)))
        max_body = max(360, min(640, int(bounds.height() * 0.60)))
        bubble.setFixedWidth(width)
        bubble.set_html_content(html_text, plain_text)
        bubble.setToolTip("按住顶部标题栏拖动 · 滚轮滚动 · 可选中文字 · Esc 关闭")
        bubble.show()
        bubble.fit_to_content(max_body)
        x = bounds.center().x() - bubble.width() // 2
        y = bounds.center().y() - bubble.height() // 2
        bubble.move(x, y)
        bubble.raise_()
        bubble.activateWindow()
        bubble.text_browser.setFocus(Qt.FocusReason.MouseFocusReason)
        log_event(
            f"document bubble shown size={bubble.width()}x{bubble.height()} "
            f"screen={bounds.width()}x{bounds.height()} pos=({x},{y})"
        )

    def hide_document_bubble(self) -> None:
        if self._document_bubble is not None and self._document_bubble.isVisible():
            self._document_bubble.hide()
            log_event("document bubble hidden")

    def _work_reminder_allowed(self, urgency: str) -> bool:
        level = str(self.settings.get("feishu_bubble_level", "medium"))
        if level not in FEISHU_REMINDER_LEVELS:
            level = "medium"
        if level == "off":
            return False
        return _WORK_URGENCY_RANK.get(urgency, 0) >= FEISHU_REMINDER_LEVELS[level][1]

    def _work_voice_allowed(self, urgency: str) -> bool:
        level = str(self.settings.get("feishu_voice_level", "high"))
        if level not in FEISHU_REMINDER_LEVELS:
            level = "high"
        if level == "off":
            return False
        return _WORK_URGENCY_RANK.get(urgency, 0) >= FEISHU_REMINDER_LEVELS[level][1]

    def _document_tts_mode(self) -> str:
        mode = str(self.settings.get("feishu_doc_tts_mode", "title"))
        if mode not in FEISHU_DOC_TTS_MODES:
            mode = "title"
        return mode

    def on_work_reminder(self, reminder: dict) -> None:
        """Queue a Feishu work reminder until the conversational UI is idle."""
        if not isinstance(reminder, dict):
            return
        urgency = str(reminder.get("urgency") or "")
        kind = str(reminder.get("kind") or "message")
        if not self._work_reminder_allowed(urgency):
            return
        queued = dict(reminder)
        queued["_queued_monotonic"] = time.monotonic()
        self._work_reminders.append(queued)
        log_event(
            f"work reminder queued kind={kind} urgency={urgency} "
            f"queue={len(self._work_reminders)}"
        )
        self._drain_work_reminders()

    def _drain_work_reminders(self) -> None:
        if self._closing:
            return
        while (
            self._work_reminders
            and not self._work_reminder_allowed(
                str(self._work_reminders[0].get("urgency") or "")
            )
        ):
            self._work_reminders.pop(0)
        if not self._work_reminders:
            return
        if (
            self.busy
            or self.playing
            or self.chat_busy
            or self.agent_busy
            or self.pending_reply is not None
        ):
            return
        if time.monotonic() < self._work_reminder_cooldown_until:
            return
        reminder = self._work_reminders[0]
        urgency = str(reminder.get("urgency") or "")
        reminder_kind = str(reminder.get("kind") or "message")
        if reminder_kind == "document":
            mode = self._document_tts_mode()
            wants_voice = mode == "title" or (
                mode == "summary" and bool(str(reminder.get("tts_line") or "").strip())
            )
        else:
            wants_voice = self._work_voice_allowed(urgency) and bool(
                str(reminder.get("tts_line") or "").strip()
            )
        if wants_voice and not self.ready:
            # At app startup the TTS worker needs ~10 seconds to load.  Do not
            # spend a voice reminder while it is still loading; wait (bounded)
            # so the document card and its speech arrive together.
            queued_at = float(reminder.get("_queued_monotonic") or time.monotonic())
            if time.monotonic() - queued_at < 30.0:
                return
        self._present_work_reminder(self._work_reminders.pop(0))

    def _present_work_reminder(self, reminder: dict) -> None:
        urgency = str(reminder.get("urgency") or "low")
        kind = str(reminder.get("kind") or "message")
        summary = re.sub(r"\s+", " ", str(reminder.get("summary") or "")).strip()
        spoken = re.sub(r"\s+", " ", str(reminder.get("spoken_line") or "")).strip()
        action = re.sub(r"\s+", " ", str(reminder.get("action_item") or "")).strip()
        tts_line = str(reminder.get("tts_line") or "").strip()
        if kind == "document":
            title = re.sub(r"\s+", " ", str(reminder.get("title") or "")).strip() or "飞书文档"
            sender = re.sub(r"\s+", " ", str(reminder.get("sender_name") or "")).strip()
            points = reminder.get("key_points")
            if not isinstance(points, (list, tuple)):
                points = []
            heading = "飞书文档 · 摘要"
            if sender:
                heading += f"（{sender} 分享）"
            bubble_text = f"{heading}\n《{title}》\n{summary}"
            for point in points:
                point_text = re.sub(r"\s+", " ", str(point or "")).strip()
                if point_text:
                    bubble_text += f"\n• {point_text}"
            self._current_document_context = {
                "url": str(reminder.get("url") or "").strip(),
                "title": title,
            }
            self._ensure_document_bubble().set_ask_available(True)
            self._show_document_bubble(
                build_document_digest_html(reminder),
                bubble_text,
            )
            title_announcement = f"新しい資料が届いたよ。タイトルは「{title}」。"
            # The regular chat bubble is the text counterpart of the document
            # title TTS line; the HTML reading card is an additional window.
            self.show_bubble(title_announcement, 12000)
        else:
            heading = "飞书 · 高优先" if urgency == "high" else "飞书 · 新消息"
            bubble_text = f"{heading}\n{spoken or summary}"
            if action:
                bubble_text += f"\n→ {action}"
            self.show_bubble(bubble_text[:260], 12000)
        self._work_reminder_cooldown_until = time.monotonic() + (
            60.0 if kind == "document" else 10.0
        )
        if kind == "document":
            doc_tts_mode = self._document_tts_mode()
            can_speak = (
                doc_tts_mode != "off"
                and (doc_tts_mode == "title" or bool(tts_line))
                and self.ready
                and is_safe_to_speak()
            )
        else:
            doc_tts_mode = ""
            can_speak = (
                self._work_voice_allowed(urgency)
                and bool(tts_line)
                and self.ready
                and is_safe_to_speak()
            )
        log_event(
            f"work reminder delivered kind={kind} urgency={urgency} tts={can_speak} "
            f"tts_ready={self.ready} "
            f"queue_left={len(self._work_reminders)}"
        )
        if not can_speak:
            return
        if kind == "document":
            if doc_tts_mode == "title":
                speech_text = title_announcement
            else:
                speech_text = tts_line
        else:
            speech_text = tts_line
        self.speech_chunks = split_for_speech(speech_text)
        self.speech_chunk_index = 0
        self.speech_display_spans = []
        self.speech_tone = "认真"
        self.speech_motion = "Talk"
        self.typing_mode = False
        log_event(
            f"work reminder split into {len(self.speech_chunks)} speech chunks "
            f"(lengths={[len(chunk) for chunk in self.speech_chunks]})"
        )
        self.speak_current_chunk()

    def begin_typing(self, text: str) -> None:
        """Show an empty terminal cursor until speech progress starts revealing text."""
        self.bubble_timer.stop()
        self._bubble_linger_override_ms = None
        self.typing_mode = True
        self.typing_full_text = text
        self.typing_revealed = 0
        self.bubble.set_base_text("", reset_blink=True)
        self.bubble.show()
        self._fit_bubble_height()
        self.bubble.animate_in(QPoint(self.bubble.x(), self.bubble.y()))

    def _fit_bubble_height(self) -> None:
        """Fit the custom-painted card and keep its lower border fixed."""
        max_body = max(48, self.bubble_bottom - self.bubble_top_margin)
        self.bubble.fit_to_content(max_body)
        self.bubble.move(7, self.bubble_bottom - self.bubble.body_height)

    def hide_bubble(self) -> None:
        self.bubble_timer.stop()
        self._bubble_linger_override_ms = None
        self.bubble.setToolTip("")
        self.bubble.hide()
        log_event("speech bubble hidden")

    def open_input_panel(self) -> None:
        if self.agent_busy:
            log_event("input panel ignored while desktop agent is busy")
            return
        if self.chat_busy:
            self.show_bubble("考え中……少し待ってね。", 2200)
            return
        if not self.ready or self.busy or self.playing:
            self.show_bubble("今はお話し中……少し待ってね。", 2200)
            return
        if self.input_panel is not None and self.input_panel.isVisible():
            self.input_panel.raise_()
            self.input_panel.activateWindow()
            self.input_panel.focus_editor()
            return
        panel = InputPanel(self)
        panel.submitted.connect(self.submit_user_message)
        panel.finished.connect(self.on_input_panel_closed)
        self.input_panel = panel
        panel.adjustSize()
        screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        g = screen.availableGeometry() if screen is not None else None
        x = self.x() + (self.width() - panel.width()) // 2
        if self.bubble.isVisible():
            # A bubble is currently showing above the head: dock the input
            # above it instead of covering it.
            anchor_bottom = self.y() + self.bubble.y() - 10
            anchor = "above_bubble"
        else:
            # Default: use the bubble's usual spot, just above the L2D head.
            anchor_bottom = self.y() + self.bubble_bottom
            anchor = "bubble_dock"
        y = anchor_bottom - panel.height()
        if g is not None:
            x = min(max(x, g.left()), g.right() - panel.width() + 1)
            y = min(max(y, g.top()), g.bottom() - panel.height() + 1)
        panel.move(x, y)
        panel.show()
        panel.raise_()
        panel.activateWindow()
        panel.focus_editor()
        log_event(f"input panel opened anchor={anchor} panel=({x},{y},{panel.width()},{panel.height()})")

    def on_input_panel_closed(self, _result: int) -> None:
        self.input_panel = None

    def on_document_ask_requested(self) -> None:
        meta = self._current_document_context
        if not meta or not str(meta.get("url") or "").strip():
            self.show_bubble("当前没有可追问的文档。", 3000)
            return
        self.open_document_question_panel(meta)

    def open_document_question_panel(self, meta: dict[str, str]) -> None:
        if self.agent_busy:
            log_event("document question panel ignored while desktop agent is busy")
            return
        if self.chat_busy or self.document_qa_worker.busy:
            self.show_bubble("还在回答问题，稍等一下。", 2200)
            return
        if not self.ready or self.busy or self.playing or self.pending_reply is not None:
            self.show_bubble("今はお話し中……少し待ってね。", 2200)
            return
        if self.input_panel is not None and self.input_panel.isVisible():
            self.input_panel.reject()
        title = str(meta.get("title") or "飞书文档")
        panel = InputPanel(
            self,
            header_text="AMADEUS // DOCUMENT QUESTION",
            placeholder=f"就《{title[:36]}》提问…",
        )
        panel.submitted.connect(
            lambda question, context=dict(meta): self.submit_document_question(
                context, question
            )
        )
        panel.finished.connect(self.on_input_panel_closed)
        self.input_panel = panel
        panel.adjustSize()
        screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        g = screen.availableGeometry() if screen is not None else None
        x = self.x() + (self.width() - panel.width()) // 2
        if self.bubble.isVisible():
            anchor_bottom = self.y() + self.bubble.y() - 10
            anchor = "above_bubble"
        else:
            anchor_bottom = self.y() + self.bubble_bottom
            anchor = "bubble_dock"
        y = anchor_bottom - panel.height()
        if g is not None:
            x = min(max(x, g.left()), g.right() - panel.width() + 1)
            y = min(max(y, g.top()), g.bottom() - panel.height() + 1)
        panel.move(x, y)
        panel.show()
        panel.raise_()
        panel.activateWindow()
        panel.focus_editor()
        log_event(f"document question panel opened anchor={anchor}")

    def submit_document_question(
        self, meta: dict[str, str], question: str
    ) -> None:
        question = question.strip()
        if not question or self.chat_busy or self.agent_busy:
            return
        if not self.ready or self.busy or self.playing:
            self.show_bubble("今はお話し中……少し待ってね。", 2200)
            return
        api_key = str(self.settings.get("api_key", "")).strip()
        if not api_key:
            self.show_bubble("还没有配置 LLM API Key。", 4500)
            return
        if not self.document_qa_worker.request(
            str(meta.get("url") or ""),
            title=str(meta.get("title") or ""),
            question=question,
            api_key=api_key,
            reply_language=str(self.settings.get("reply_language", "zh")),
        ):
            self.show_bubble("文档追问暂时无法开始。", 3000)
            return
        self.chat_busy = True
        self.canvas.set_thinking_face(True)
        self.show_bubble("正在翻看这篇文档……")
        log_event(
            f"document question submitted chars={len(question)} "
            f"language={self.settings.get('reply_language', 'zh')}"
        )

    def on_document_qa_started(self) -> None:
        log_event("document question request started")

    def on_document_qa_succeeded(self, result: dict) -> None:
        answer = str(result.get("answer") or "").strip()
        tts_line = str(result.get("tts_line") or answer).strip()
        sources = result.get("sources")
        if not isinstance(sources, list):
            sources = []
        title = str(result.get("title") or "飞书文档")
        source_parts = [part for part in [f"《{title}》"] if part]
        source_parts.extend(str(item).strip() for item in sources if str(item).strip())
        display = answer
        if source_parts:
            display += "\n来源：" + " · ".join(source_parts)
        log_event(
            f"document question answered chars={len(answer)} "
            f"tts_chars={len(tts_line)} sources={len(sources)}"
        )
        self.on_ds_reply(
            {
                "reply": display,
                "speech": tts_line,
                "tone": "认真",
                "motion": "Talk",
                "reply_language": self.settings.get("reply_language", "zh"),
                "memory_enabled": False,
                "web_search_enabled": False,
            }
        )

    def on_document_qa_failed(self, message: str) -> None:
        self.chat_busy = False
        self.canvas.set_thinking_face(False)
        safe = str(message or "未知错误")[:300]
        self.show_bubble(f"文档追问暂时失败：{safe}", 9000)
        log_event(f"document question failed: {safe}")

    def _screen_awareness_interval_minutes(self) -> int:
        try:
            value = int(
                self.settings.get(
                    "screen_awareness_interval_minutes",
                    SCREEN_AWARENESS_DEFAULT_INTERVAL,
                )
            )
        except (TypeError, ValueError):
            value = SCREEN_AWARENESS_DEFAULT_INTERVAL
        return max(
            SCREEN_AWARENESS_MIN_INTERVAL,
            min(value, SCREEN_AWARENESS_MAX_INTERVAL),
        )

    def _sample_user_foreground(self) -> None:
        """Keep the last non-Amadeus foreground window for read-only chat."""
        try:
            pid, title = foreground_window_info()
        except Exception:
            return
        if not pid or pid == os.getpid():
            return
        try:
            app = desktop_context.process_name_for_pid(pid)
        except Exception:
            app = ""
        title = " ".join(str(title or "").split()).strip()[:300]
        if not app and not title:
            return
        sensitive = bool(title and is_sensitive_window_title(title))
        self._last_user_foreground = {
            "pid": int(pid),
            "app": app[:160],
            "title": "" if sensitive else title,
            "sensitive_title": sensitive,
            "at": time.time(),
        }

    def last_user_foreground_snapshot(self) -> dict:
        snapshot = self._last_user_foreground
        return dict(snapshot) if isinstance(snapshot, dict) else {}

    def on_activity_lookup_started(self, tool_name: str) -> None:
        log_event(f"deepseek activity tool requested name={tool_name}")
        if not (self.chat_busy and self.bubble.isVisible()):
            return
        japanese = self.settings.get("reply_language") != "zh"
        label = "今の様子をちょっと見てみるね……" if japanese else "正在看看你现在的活动……"
        self.show_bubble(label)

    def _create_agent_controller(self, parent=None):
        api_key = str(self.settings.get("api_key", "")).strip()
        if not api_key:
            raise RuntimeError("还没有配置 LLM API Key")
        if self._agent_browser_session is None:
            self._agent_browser_session = BrowserSession()
        full_permission = self.settings.get("agent_full_permission", False) is True
        registry = build_desktop_tool_registry(
            foreground_provider=self.last_user_foreground_snapshot,
            screen_activity_provider=self.screen_awareness_context_for_chat,
            browser_session=self._agent_browser_session,
            full_permission=full_permission,
        )
        model = DeepSeekAgentModel(
            api_key,
            thinking=str(self.settings.get("thinking_level", "low")),
            stream=True,
        )
        risk_judge = DeepSeekRiskJudge(api_key)
        step_summarizer = DeepSeekStepSummarizer(api_key)
        return AgentController(
            model,
            registry,
            risk_judge=risk_judge,
            step_summarizer=step_summarizer,
            log_fn=log_event,
            full_permission=full_permission,
            parent=parent,
        )

    def _wire_agent_controller(self, controller: AgentController) -> None:
        controller.stepStarted.connect(self.on_agent_step_started)
        controller.stepSummary.connect(self.on_agent_step_summary)
        controller.reasoningDelta.connect(self.on_agent_reasoning_delta)
        controller.toolStarted.connect(self.on_agent_tool_started)
        controller.toolFinished.connect(self.on_agent_tool_finished)
        controller.confirmationRequested.connect(self.on_agent_confirmation_requested)
        controller.taskFinished.connect(self.on_agent_finished)

    def start_agent_task(self, goal: str) -> None:
        """Compatibility entry for direct/UI-less task starts (tests)."""
        goal = str(goal or "").strip()
        if not goal or self.agent_busy:
            return
        if self.chat_busy or self.busy or self.playing or self.pending_reply is not None:
            self.show_bubble("现在正忙，等当前回复或语音结束后再开始电脑任务。", 3200)
            return
        if not self.ready:
            self.show_bubble("语音还在加载；等桌宠就绪后再开始电脑任务。", 3200)
            return
        try:
            controller = self._create_agent_controller(parent=self)
        except Exception as exc:
            log_event(f"agent controller init failed: {type(exc).__name__}: {exc}")
            self.show_bubble("电脑任务初始化失败。", 4500)
            return
        self._wire_agent_controller(controller)
        self._agent_tool_box = None
        self._agent_ui_started = False
        self._current_agent_goal = goal
        self.agent_controller = controller
        self.agent_busy = True
        self._agent_step_summary = ""
        self.canvas.set_thinking_face(True)
        try:
            accepted = controller.start_task(goal)
        except Exception as exc:
            accepted = False
            log_event(f"agent task start failed: {type(exc).__name__}: {exc}")
        if not accepted:
            self.agent_busy = False
            self.agent_controller = None
            self.canvas.set_thinking_face(False)
            self.show_bubble("电脑任务没能启动。", 4000)
            return
        self._refresh_tray_menu()
        log_event(f"desktop agent task requested chars={len(goal)}")

    def run_pc_task_from_chat(self, goal: str) -> dict:
        """Blocking ``execute_pc_task`` bridge for DeepSeekClient._run.

        Runs in the normal-chat worker thread.  The subagent's controller is
        created without a main-thread parent; progress, confirmations and final
        status still reach the UI through Qt's queued signals.  The chat worker
        blocks here until the subagent finishes, then returns only a compact
        result summary to the main brain.
        """
        goal = str(goal or "").strip()
        if not goal:
            return {"ok": False, "status": "error", "summary": "电脑任务目标为空。"}
        if self.agent_busy:
            return {
                "ok": False,
                "status": "error",
                "summary": "已经有一个电脑任务在执行，等它完成后再试。",
            }
        try:
            controller = self._create_agent_controller(parent=None)
        except Exception as exc:
            log_event(f"agent controller init failed (chat tool): {type(exc).__name__}: {exc}")
            return {
                "ok": False,
                "status": "error",
                "summary": "电脑任务初始化失败。",
                "error": f"{type(exc).__name__}: {str(exc)[:200]}",
            }
        self._wire_agent_controller(controller)
        box = {"event": threading.Event(), "result": None}
        self._agent_tool_box = box
        self._agent_ui_started = False
        self._current_agent_goal = goal
        self._agent_step_summary = ""
        self.agent_controller = controller
        self.agent_busy = True
        try:
            accepted = controller.start_task(goal)
        except Exception as exc:
            accepted = False
            log_event(f"agent task start failed (chat tool): {type(exc).__name__}: {exc}")
        if not accepted:
            self.agent_busy = False
            self.agent_controller = None
            self._agent_tool_box = None
            return {
                "ok": False,
                "status": "error",
                "summary": "电脑任务没能启动。",
            }
        log_event(f"desktop agent task from chat tool chars={len(goal)}")
        box["event"].wait()
        return box["result"] or {
            "ok": False,
            "status": "error",
            "summary": "电脑任务结束时没有返回结果。",
        }

    def request_agent_stop(self) -> bool:
        if not self.agent_busy or self.agent_controller is None:
            self.show_bubble("现在没有正在执行的电脑任务。", 2600)
            return False
        ok = self.agent_controller.request_stop()
        if ok:
            log_event("desktop agent stop requested")
        return ok

    def _ensure_agent_trace_dialog(self) -> AgentTraceDialog:
        trace = self._agent_trace_dialog
        if trace is None:
            trace = AgentTraceDialog(self)
            self._agent_trace_dialog = trace
        return trace

    def show_agent_trace(self) -> None:
        trace = self._agent_trace_dialog
        if trace is None:
            return
        trace.show()
        trace.raise_()
        trace.activateWindow()

    def on_agent_step_started(self, _task_id: str, step: int, max_steps: int) -> None:
        self._agent_step_summary = ""
        if not self._agent_ui_started:
            self._agent_ui_started = True
            self.bubble_timer.stop()
            self.bubble.hide()
            self.canvas.set_thinking_face(True)
            self._ensure_agent_trace_dialog().begin_task(self._current_agent_goal)
            self._refresh_tray_menu()
            if self.settings.get("agent_show_reasoning", False) is True:
                self.show_agent_trace()
        trace = self._agent_trace_dialog
        if trace is not None:
            trace.begin_step(step, max_steps)

    def on_agent_step_summary(self, _task_id: str, _step: int, summary: str) -> None:
        clean = " ".join(str(summary or "").split()).strip()[:260]
        if not clean:
            return
        self._agent_step_summary = clean
        if self.agent_busy:
            self.show_bubble(
                self._agent_step_summary, 600000, allow_during_agent=True
            )

    def on_agent_reasoning_delta(self, _task_id: str, delta: str) -> None:
        if self.settings.get("agent_show_reasoning", False) is not True:
            return
        trace = self._agent_trace_dialog
        if trace is not None:
            trace.append_reasoning(delta)

    def on_agent_tool_started(self, _task_id: str, _step: int, display_name: str) -> None:
        trace = self._agent_trace_dialog
        if trace is not None:
            trace.append_tool(display_name)
        log_event(f"desktop agent tool started name={display_name}")

    def on_agent_tool_finished(
        self, _task_id: str, _step: int, name: str, ok: bool, summary: str
    ) -> None:
        trace = self._agent_trace_dialog
        if trace is not None:
            trace.append_tool_result(name, ok, summary)
        log_event(f"desktop agent tool finished name={name} ok={ok}")

    def on_agent_confirmation_requested(self, payload: dict) -> None:
        if not isinstance(payload, dict):
            return
        self._close_agent_confirmation_dialog()
        request_id = str(payload.get("request_id") or "")
        dialog = AgentConfirmationDialog(payload, self)
        dialog.accepted.connect(
            lambda rid=request_id: self._resolve_agent_confirmation(rid, True)
        )
        dialog.rejected.connect(
            lambda rid=request_id: self._resolve_agent_confirmation(rid, False)
        )
        dialog.finished.connect(
            lambda _result, d=dialog: self._on_agent_confirmation_dialog_closed(d)
        )
        self._agent_confirmation_dialog = dialog
        trace = self._agent_trace_dialog
        if trace is not None:
            trace.append_confirmation_requested(
                str(payload.get("display_name") or payload.get("tool") or "操作"),
                str(payload.get("reason") or ""),
            )
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        log_event("desktop agent confirmation requested")

    def _resolve_agent_confirmation(self, request_id: str, approved: bool) -> None:
        controller = self.agent_controller
        if controller is None:
            return
        resolved = controller.resolve_confirmation(request_id, approved)
        trace = self._agent_trace_dialog
        if trace is not None:
            trace.append_confirmation_resolved(approved, resolved)
        log_event(f"desktop agent confirmation resolved approved={approved} ok={resolved}")

    def _on_agent_confirmation_dialog_closed(self, dialog) -> None:
        if self._agent_confirmation_dialog is dialog:
            self._agent_confirmation_dialog = None

    def _close_agent_confirmation_dialog(self) -> None:
        dialog = self._agent_confirmation_dialog
        if dialog is None:
            return
        self._agent_confirmation_dialog = None
        try:
            dialog.blockSignals(True)
            dialog.close()
        except Exception:
            pass

    def on_agent_finished(self, result: dict) -> None:
        status = str(result.get("status") or "error")
        reply = str(result.get("reply") or "").strip()
        speech = str(result.get("speech") or "").strip()
        steps = result.get("steps")
        elapsed = result.get("elapsed")
        tool_box = self._agent_tool_box
        self._agent_tool_box = None
        self._agent_ui_started = False
        self.agent_busy = False
        self.agent_controller = None
        self._agent_step_summary = ""
        self._close_agent_confirmation_dialog()
        self._refresh_tray_menu()
        self.canvas.set_thinking_face(False)
        log_event(
            f"desktop agent finished status={status} steps={steps} "
            f"elapsed={elapsed} speech_chars={len(speech)}"
        )
        if not reply:
            reply = "电脑任务已经停止。"
        trace = self._agent_trace_dialog
        if trace is not None:
            trace.append_final(status, reply)
        if tool_box is not None:
            tool_box["result"] = {
                "ok": status == "completed",
                "status": status,
                "summary": reply,
                "error": str(result.get("error") or ""),
            }
            tool_box["event"].set()
            if self.chat_busy:
                self.canvas.set_thinking_face(True)
            return
        if status == "completed":
            self.last_reply = reply
            self.canvas.set_tone_face("认真")
            if speech:
                self.begin_typing(reply)
                self.pending_reply = (reply, speech, "认真", "Talk")
                self.try_start_reply_speech()
            else:
                self.show_bubble(reply, 15000)
        else:
            self.show_bubble(reply, 12000)

    def _reset_screen_awareness_schedule(self) -> None:
        # First look one minute after enabling/startup; later checks wait the
        # configured interval measured from the last attempted observation.
        interval_seconds = self._screen_awareness_interval_minutes() * 60
        self._last_screen_attempt = time.monotonic() - max(
            0.0, float(interval_seconds - 60)
        )

    def start_screen_awareness_timer(self) -> None:
        """Called by main() after the window is shown (kept out of tests)."""
        if self._screen_awareness_timer.isActive():
            return
        self._reset_screen_awareness_schedule()
        self._screen_awareness_timer.start()

    def _screen_awareness_tick(self) -> None:
        if self._closing or self.settings.get("screen_awareness_enabled", True) is not True:
            return
        if self.screen_awareness_worker.busy:
            return
        interval_seconds = self._screen_awareness_interval_minutes() * 60
        now = time.monotonic()
        if now - self._last_screen_attempt < interval_seconds:
            return
        api_key = str(self.settings.get("api_key", "")).strip()
        if not api_key:
            return
        if (
            self.chat_busy
            or self.agent_busy
            or self.busy
            or self.playing
            or self.pending_reply is not None
            or self.document_qa_worker.busy
            or not self.ready
        ):
            return
        foreground_pid, foreground_title = foreground_window_info()
        if foreground_pid and foreground_pid == os.getpid():
            return
        if foreground_title and is_sensitive_window_title(foreground_title):
            self._last_screen_attempt = now
            log_event("screen awareness skipped sensitive foreground window")
            return
        screen = (
            QApplication.screenAt(QCursor.pos())
            or self.screen()
            or QApplication.primaryScreen()
        )
        if screen is None:
            return
        try:
            pixmap = screen.grabWindow(0)
        except Exception as exc:
            log_event(f"screen awareness capture failed: {type(exc).__name__}")
            self._last_screen_attempt = now
            return
        if pixmap.isNull():
            log_event("screen awareness capture empty")
            self._last_screen_attempt = now
            return
        image_png = encode_screen_image(pixmap)
        if not image_png:
            log_event("screen awareness encode failed")
            self._last_screen_attempt = now
            return
        if self.screen_awareness_worker.request(image_png, api_key=api_key):
            self._last_screen_attempt = now
            log_event(
                f"screen awareness requested image={pixmap.width()}x{pixmap.height()} "
                f"bytes={len(image_png)}"
            )

    def on_screen_awareness_started(self) -> None:
        log_event("screen awareness request started")

    def on_screen_awareness_succeeded(self, result: dict) -> None:
        if self.settings.get("screen_awareness_enabled", True) is not True:
            return
        activity = re.sub(
            r"\s+", " ", str(result.get("activity") or "")
        ).strip()[:240]
        if not activity:
            return
        self._screen_observation = {"activity": activity, "at": time.time()}
        log_event(f"screen awareness updated activity_chars={len(activity)}")
        self._maybe_request_proactive_screen(activity)

    def on_screen_awareness_failed(self, message: str) -> None:
        log_event(f"screen awareness failed: {str(message or '')[:240]}")

    def _proactive_screen_ready(self) -> bool:
        if self._closing:
            return False
        if self.settings.get("screen_awareness_enabled", True) is not True:
            return False
        if self.settings.get("screen_awareness_proactive", True) is not True:
            return False
        if self._proactive_in_flight:
            return False
        if (
            self.chat_busy
            or self.agent_busy
            or self.deepseek.busy
            or self.busy
            or self.playing
            or self.pending_reply is not None
            or not self.ready
        ):
            return False
        try:
            return bool(is_safe_to_speak())
        except Exception:
            return False

    @staticmethod
    def _activity_is_worth_commenting(activity: str) -> bool:
        text = re.sub(r"\s+", " ", str(activity or "")).strip().lower()
        if len(text) < 6:
            return False
        vague_words = (
            "看不出",
            "看不清",
            "无法判断",
            "不确定",
            "锁屏",
            "登录界面",
            "私密聊天",
            "敏感信息",
            "无法辨认",
        )
        return not any(word in text for word in vague_words)

    def _same_activity_recently_commented(self, activity: str, now: float) -> bool:
        if not self._last_proactive_activity:
            return False
        recent_window = max(
            3600.0, float(self._screen_awareness_interval_minutes() * 60 * 4)
        )
        if now - self._last_proactive_at > recent_window:
            return False
        left = re.sub(r"\s+", "", activity).lower()
        right = re.sub(r"\s+", "", self._last_proactive_activity).lower()
        return difflib.SequenceMatcher(None, left, right).ratio() >= 0.82

    def _maybe_request_proactive_screen(self, activity: str) -> None:
        if not self._proactive_screen_ready():
            return
        if not self._activity_is_worth_commenting(activity):
            log_event("screen awareness proactive skipped because observation is vague")
            return
        now = time.time()
        if self._same_activity_recently_commented(activity, now):
            log_event("screen awareness proactive skipped because activity is unchanged")
            return
        api_key = str(self.settings.get("api_key", "")).strip()
        if not api_key:
            return
        self._proactive_in_flight = True
        self._proactive_pending_activity = activity
        self.chat_busy = True
        log_event("screen awareness proactive requested via normal chat pipeline")
        if not self.deepseek.ask(
            "", self.settings, ambient_context=activity, unprompted=True
        ):
            self._proactive_in_flight = False
            self.chat_busy = False
            self._proactive_pending_activity = ""

    def screen_awareness_context_for_chat(self) -> str:
        if self.settings.get("screen_awareness_enabled", True) is not True:
            return ""
        observation = self._screen_observation
        if not isinstance(observation, dict):
            return ""
        try:
            age = max(0.0, time.time() - float(observation.get("at") or 0))
        except (TypeError, ValueError):
            return ""
        max_age = max(
            1800.0,
            float(self._screen_awareness_interval_minutes() * 60 * 2),
        )
        if age > max_age:
            self._screen_observation = None
            return ""
        activity = str(observation.get("activity") or "").strip()
        if not activity:
            return ""
        minutes = max(1, int(age // 60)) if age >= 60 else 0
        age_text = f"约 {minutes} 分钟前" if minutes else "刚刚"
        return f"{age_text}自动观察到：{activity}"

    def set_screen_awareness_enabled(self, enabled: bool) -> None:
        value = bool(enabled)
        self.settings["screen_awareness_enabled"] = value
        save_config(self.settings)
        if not value:
            self._screen_observation = None
        else:
            self._reset_screen_awareness_schedule()
        log_event(f"config updated: screen_awareness_enabled={value}")
        if value:
            interval = self._screen_awareness_interval_minutes()
            proactive_text = (
                "观察后会主动搭话"
                if self.settings.get("screen_awareness_proactive", True) is True
                else "只作为聊天背景，不主动搭话"
            )
            self.show_bubble(
                f"屏幕感知已开启：启动约 1 分钟后先看一次，之后每 {interval} 分钟观察全屏，{proactive_text}。",
                5000,
            )
        else:
            self.show_bubble("屏幕感知已关闭，已清除当前屏幕观察摘要。", 3500)

    def open_screen_awareness_settings(self) -> None:
        dialog = ScreenAwarenessSettingsDialog(self.settings, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        if not values:
            return
        enabled = bool(values["enabled"])
        interval = int(values["interval_minutes"])
        proactive = bool(values.get("proactive", True))
        self.settings["screen_awareness_enabled"] = enabled
        self.settings["screen_awareness_interval_minutes"] = interval
        self.settings["screen_awareness_proactive"] = proactive
        save_config(self.settings)
        if not enabled:
            self._screen_observation = None
        else:
            self._reset_screen_awareness_schedule()
        log_event(
            f"config updated: screen_awareness_enabled={enabled} "
            f"screen_awareness_interval_minutes={interval} "
            f"screen_awareness_proactive={proactive}"
        )
        self.show_bubble(
            (
                f"屏幕感知已保存：每 {interval} 分钟观察一次全屏，"
                + ("并用摘要主动搭话。" if proactive else "只作为聊天背景。")
                if enabled
                else "屏幕感知已关闭。"
            ),
            4000,
        )

    def set_screen_awareness_proactive(self, enabled: bool) -> None:
        value = bool(enabled)
        self.settings["screen_awareness_proactive"] = value
        save_config(self.settings)
        log_event(f"config updated: screen_awareness_proactive={value}")
        self.show_bubble(
            "屏幕感知主动搭话已开启。" if value else "屏幕感知主动搭话已关闭，仍会观察并作为聊天背景。",
            3500,
        )

    def start_feishu_task_startup(self) -> None:
        if self._closing:
            return
        QTimer.singleShot(1500, lambda: self.sync_feishu_tasks(reason="startup"))

    def sync_feishu_tasks(self, reason: str = "manual") -> bool:
        if self._closing or self.feishu_task_worker.busy:
            if reason == "manual":
                self.show_bubble("飞书任务正在同步中，稍等一下。", 2500)
            return False
        if not self.feishu_task_worker.request(reason):
            if reason == "manual":
                self.show_bubble("暂时无法开始同步飞书任务。", 3000)
            return False
        if reason == "manual":
            self.show_bubble("正在同步飞书任务……", 4000)
        log_event(f"feishu task sync requested reason={reason}")
        return True

    def on_feishu_tasks_started(self, reason: str) -> None:
        log_event(f"feishu task sync started reason={reason}")

    def on_feishu_tasks_succeeded(self, result: dict) -> None:
        tasks = result.get("tasks")
        self._feishu_tasks = list(tasks) if isinstance(tasks, list) else []
        self._feishu_tasks_synced_at = str(result.get("synced_at") or "")
        self._feishu_tasks_stale = False
        log_event(
            f"feishu task sync done total={len(self._feishu_tasks)} "
            f"mine={self._count_my_feishu_tasks()} "
            f"added={result.get('added')} updated={result.get('updated')} "
            f"removed={result.get('removed')}"
        )
        self.show_feishu_tasks_card()

    def on_feishu_tasks_failed(self, reason: str, message: str) -> None:
        safe = str(message or "未知错误")[:300]
        log_event(f"feishu task sync failed reason={reason}: {safe}")
        if reason == "manual":
            self.show_bubble(f"飞书任务同步失败：{safe}", 9000)
        elif self._feishu_tasks_synced_at:
            self._feishu_tasks_stale = True
            self.show_feishu_tasks_card()
            self.show_bubble("飞书任务同步失败，显示上次缓存。", 5000)

    def show_feishu_tasks(self) -> None:
        if not self._feishu_tasks_synced_at and not self._feishu_tasks:
            self.sync_feishu_tasks(reason="manual")
            return
        self.show_feishu_tasks_card()

    def _count_my_feishu_tasks(self) -> int:
        return sum(1 for task in self._feishu_tasks if task.get("is_mine", True))

    def show_feishu_tasks_card(self) -> None:
        html = build_task_list_html(
            self._feishu_tasks,
            synced_at=self._feishu_tasks_synced_at,
            stale=self._feishu_tasks_stale,
        )
        self._current_document_context = None
        self._ensure_document_bubble().set_ask_available(False)
        self._show_document_bubble(
            html,
            f"飞书未完成任务（{self._count_my_feishu_tasks()}）",
        )
        log_event(
            f"feishu task card shown count={self._count_my_feishu_tasks()} "
            f"with_context={len(self._feishu_tasks) - self._count_my_feishu_tasks()}"
        )

    def submit_user_message(self, text: str) -> None:
        text = text.strip()
        if not text or self.chat_busy or self.agent_busy:
            return
        if not self.ready or self.busy or self.playing:
            self.show_bubble("今はお話し中……少し待ってね。", 2200)
            return
        self.chat_busy = True
        self.show_bubble("考え中……")
        log_event(f"user_message chars={len(text)}")
        if not self.deepseek.ask(
            text,
            self.settings,
            ambient_context=self.screen_awareness_context_for_chat(),
        ):
            self.chat_busy = False
            self.canvas.set_thinking_face(False)

    def on_ds_started(self, thinking: str) -> None:
        log_event(f"deepseek request started thinking={thinking}")
        self.canvas.set_thinking_face(True)

    def on_ds_reply(self, result: dict) -> None:
        self.chat_busy = False
        # Bubble text follows the selected display language; TTS always reads
        # the Japanese 'speech' field (equal to 'reply' in Japanese mode).
        self.last_reply = re.sub(r"\s+", " ", result["reply"]).strip()
        is_proactive = bool(result.get("proactive"))
        if is_proactive:
            self._proactive_in_flight = False
            self._last_proactive_reply = self.last_reply
            self._last_proactive_activity = (
                self._proactive_pending_activity
                or str((self._screen_observation or {}).get("activity") or "")
            )
            self._last_proactive_at = time.time()
            self._proactive_pending_activity = ""
        speech_text = str(result.get("speech") or self.last_reply).strip()
        # Start with just the terminal cursor; text is revealed in step with
        # the audio progress once TTS playback begins.
        self.begin_typing(self.last_reply)
        usage = result.get("usage") or {}
        log_event(
            f"deepseek reply tone={result['tone']} motion={result['motion']} "
            f"proactive={is_proactive} "
            f"motion_raw={result.get('motion_raw')!r} chars={len(self.last_reply)} "
            f"speech_chars={len(speech_text)} reply_language={result.get('reply_language', self.settings.get('reply_language', 'ja'))} "
            f"elapsed={result.get('elapsed')} reasoning_chars={result.get('reasoning_chars')} "
            f"prompt_tokens={usage.get('prompt_tokens')} completion_tokens={usage.get('completion_tokens')} "
            f"memory_enabled={result.get('memory_enabled')} "
            f"tool_rounds={result.get('tool_rounds', 0)} tool_calls={result.get('tool_calls', 0)} "
            f"memory_tool_rounds={result.get('memory_tool_rounds', 0)} "
            f"memory_tool_calls={result.get('memory_tool_calls', 0)} "
            f"memory_hits={result.get('memory_hits', 0)} "
            f"web_search_enabled={result.get('web_search_enabled')} "
            f"web_search_calls={result.get('web_search_calls', 0)} "
            f"web_fetch_calls={result.get('web_fetch_calls', 0)} "
            f"pc_task_calls={result.get('pc_task_calls', 0)} "
            f"web_search_results={result.get('web_search_results', 0)} "
            f"session_refreshed={result.get('session_refreshed', False)} "
            f"parse_retries={result.get('parse_retries', 0)} "
            f"memory_error={result.get('memory_error')!r} web_error={result.get('web_error')!r}"
        )
        self.canvas.set_tone_face(result["tone"])
        self.pending_reply = (self.last_reply, speech_text, result["tone"], result["motion"])
        self.try_start_reply_speech()
        if not is_proactive:
            self.schedule_memory_after_turn()

    def on_ds_failed(self, message: str) -> None:
        self.chat_busy = False
        self.canvas.set_thinking_face(False)
        if self._proactive_in_flight:
            self._proactive_in_flight = False
            self._proactive_pending_activity = ""
            log_event(f"screen awareness proactive chat failed: {message[:400]}")
            return
        self.show_bubble(f"暂时没法回复：{message}", 8000)
        log_event(f"deepseek error: {message[:500]}")

    def on_memory_lookup_started(self, tool_name: str) -> None:
        log_event(f"deepseek memory tool requested name={tool_name}")
        if self.chat_busy and self.bubble.isVisible():
            label = (
                "正在翻找以前的对话……"
                if self.settings.get("reply_language") == "zh"
                else "過去の記録をたどってる……"
            )
            self.show_bubble(label)

    def on_web_lookup_started(self, tool_name: str) -> None:
        log_event(f"deepseek web tool requested name={tool_name}")
        if not (self.chat_busy and self.bubble.isVisible()):
            return
        japanese = self.settings.get("reply_language") != "zh"
        if tool_name == "web_fetch":
            label = "ページを開いて確かめるわ……" if japanese else "正在打开网页核对……"
        else:
            label = "ウェブで調べてくるわ……" if japanese else "正在上网搜索……"
        self.show_bubble(label)

    def schedule_memory_after_turn(self) -> None:
        if self.memory_store is None or self.settings.get("memory_enabled", True) is not True:
            return
        self.memory_retry_timer.stop()
        self.memory_idle_timer.start()
        try:
            pending = self.memory_store.unconsolidated_count()
        except Exception as exc:
            log_event(f"memory pending count failed: {type(exc).__name__}")
            return
        if pending >= MEMORY_CONSOLIDATE_THRESHOLD_MESSAGES:
            self.request_memory_consolidation("pending_threshold")

    def startup_memory_consolidation(self) -> None:
        if self._closing:
            return
        # Only consume turns left over from before launch (or before memory
        # was re-enabled); turns created now wait for idle/threshold.
        self.request_memory_consolidation(
            "startup_catchup", up_to_turn_id=self._catchup_turn_cutoff
        )
        self.start_embedding_backfill("startup")

    def request_memory_consolidation(
        self, reason: str, up_to_turn_id: int | None = None
    ) -> bool:
        if self._closing or self.memory_store is None or self.memory_consolidator is None:
            return False
        if self.settings.get("memory_enabled", True) is not True:
            return False
        if self.agent_busy:
            return False
        if self.memory_consolidator.busy:
            return False
        try:
            pending = self.memory_store.unconsolidated_count()
        except Exception as exc:
            log_event(f"memory consolidation skipped: pending count failed {type(exc).__name__}")
            return False
        if pending < 2:
            return False
        api_key = str(self.settings.get("api_key", "")).strip()
        if not api_key:
            log_event(f"memory consolidation skipped: no API key reason={reason} pending={pending}")
            return False
        return self.memory_consolidator.request(
            api_key=api_key,
            reason=reason,
            up_to_turn_id=up_to_turn_id,
        )

    def on_memory_consolidation_started(self, reason: str) -> None:
        log_event(f"memory consolidation started reason={reason}")

    def on_memory_consolidation_succeeded(self, report: dict) -> None:
        log_event(
            f"memory consolidated reason={report.get('reason')} turns={report.get('turn_count')} "
            f"core_ops={report.get('core_ops_applied')} new_memories={len(report.get('new_memory_ids') or [])} "
            f"superseded={report.get('superseded')} summary_updated={report.get('summary_updated')} "
            f"archived={report.get('archived')} validation_notes={len(report.get('validation_notes') or [])} "
            f"elapsed={report.get('elapsed')} model={report.get('model')}"
        )
        if self.settings.get("memory_enabled", True) is not True:
            return
        self.memory_retry_timer.stop()
        try:
            pending = self.memory_store.unconsolidated_count() if self.memory_store else 0
        except Exception:
            pending = 0
        if pending >= MEMORY_CONSOLIDATE_THRESHOLD_MESSAGES or (
            int(report.get("turn_count") or 0) >= MEMORY_CONSOLIDATION_BATCH_MESSAGES
            and pending >= 2
        ):
            QTimer.singleShot(300, lambda: self.request_memory_consolidation("drain"))
        elif pending >= 2:
            self.memory_idle_timer.start()
        self.start_embedding_backfill("after_consolidation")

    def on_memory_consolidation_failed(self, message: str) -> None:
        log_event(f"memory consolidation error: {message[:500]}")
        if (
            self.settings.get("memory_enabled", True) is True
            and self.memory_store is not None
            and not self._closing
        ):
            try:
                pending = self.memory_store.unconsolidated_count()
            except Exception:
                pending = 0
            if pending >= 2:
                self.memory_retry_timer.start()

    def start_embedding_backfill(self, reason: str = "manual") -> bool:
        if (
            self._closing
            or self.memory_store is None
            or self.embedding_backfill_worker is None
            or self.settings.get("memory_enabled", True) is not True
            or self.settings.get("embedding_enabled", False) is not True
            or self.memory_store.embedder is None
        ):
            return False
        return self.embedding_backfill_worker.request(reason)

    def on_embedding_backfill_started(self, reason: str) -> None:
        try:
            stats = self.memory_store.embedding_stats() if self.memory_store else {}
        except Exception:
            stats = {}
        log_event(
            f"embedding backfill started reason={reason} "
            f"model={stats.get('model')} missing={stats.get('missing')} active={stats.get('active')}"
        )

    def on_embedding_backfill_completed(self, updated: int, error: str) -> None:
        worker = self.embedding_backfill_worker
        reason = worker.reason if worker is not None else "unknown"
        try:
            stats = self.memory_store.embedding_stats() if self.memory_store else {}
        except Exception:
            stats = {}
        if error:
            log_event(
                f"embedding backfill error reason={reason} updated={updated} "
                f"model={stats.get('model')} error={error[:280]!r}"
            )
            if (
                reason in {"enabled", "settings", "manual"}
                and self.settings.get("memory_enabled", True) is True
                and not self.chat_busy
                and not self.busy
                and not self.playing
            ):
                self.show_bubble(
                    "Embedding 调用失败，已自动回退为关键词检索。请检查 Embedding 设置。", 6000
                )
            return
        log_event(
            f"embedding backfill completed reason={reason} updated={updated} "
            f"embedded={stats.get('embedded')}/{stats.get('active')} model={stats.get('model')}"
        )
        if (
            reason in {"enabled", "settings"}
            and updated > 0
            and not self.chat_busy
            and not self.busy
            and not self.playing
        ):
            self.show_bubble(f"向量索引已更新：{updated} 条记忆。", 3500)

    def open_feishu_work_settings(self) -> None:
        dialog = FeishuWorkSettingsDialog(self.settings, self, log_fn=log_event)
        dialog.exec()
        if self.work_watch is not None:
            self.work_watch.set_interval(
                float(
                    self.settings.get(
                        "feishu_poll_interval_seconds", WORK_WATCH_INTERVAL_SECONDS
                    )
                )
            )
        self._work_reminders = [
            reminder
            for reminder in self._work_reminders
            if self._work_reminder_allowed(str(reminder.get("urgency") or ""))
        ]
        log_event(
            "feishu work settings closed "
            f"bubble_level={self.settings.get('feishu_bubble_level', 'medium')} "
            f"voice_level={self.settings.get('feishu_voice_level', 'high')} "
            f"doc_tts_mode={self.settings.get('feishu_doc_tts_mode', 'title')} "
            f"interval={self.settings.get('feishu_poll_interval_seconds', 30)} "
            f"task_triage_enabled={self.settings.get('feishu_task_triage_enabled', True)}"
        )

    def open_embedding_settings(self) -> None:
        if self.memory_store is None:
            self.show_bubble("记忆存储不可用，无法保存 Embedding 设置。", 5000)
            return
        dialog = EmbeddingConfigDialog(self.settings, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        if not values:
            return
        self.settings.update(values)
        save_config(self.settings)
        embedder = build_embedder_from_config(self.settings)
        self.memory_store.configure_embedding(
            embedder,
            min_similarity=float(
                self.settings.get(
                    "embedding_min_similarity", DEFAULT_EMBEDDING_MIN_SIMILARITY
                )
            ),
        )
        log_event(
            f"embedding settings updated enabled={self.settings.get('embedding_enabled')} "
            f"model={embedder.model_id if embedder is not None else 'disabled'} "
            f"key_configured={bool(str(self.settings.get('embedding_api_key', '')).strip())}"
        )
        if embedder is None:
            self.show_bubble(
                "Embedding 设置已保存；当前未启用语义向量，仍使用关键词检索。", 5000
            )
            return
        if self.settings.get("memory_enabled", True) is not True:
            self.show_bubble("Embedding 设置已保存；长期记忆恢复后会用新设置建立索引。", 5000)
            return
        try:
            missing = self.memory_store.missing_embedding_count()
        except Exception:
            missing = 0
        self.show_bubble(
            f"Embedding 设置已保存；正在后台为 {missing} 条记忆生成向量。"
            if missing > 0
            else "Embedding 设置已保存；向量语义检索已启用。",
            5000,
        )
        self.start_embedding_backfill("settings")

    def set_embedding_enabled(self, enabled: bool) -> None:
        if self.memory_store is None:
            self.show_bubble("记忆存储不可用，无法修改向量语义检索设置。", 5000)
            return
        if not enabled:
            self.settings["embedding_enabled"] = False
            save_config(self.settings)
            self.memory_store.configure_embedding(
                None,
                min_similarity=float(
                    self.settings.get(
                        "embedding_min_similarity", DEFAULT_EMBEDDING_MIN_SIMILARITY
                    )
                ),
            )
            log_event("config updated: embedding_enabled=False")
            self.show_bubble("向量语义检索已关闭；仍使用 FTS5 关键词检索。", 3500)
            return
        if self.settings.get("memory_enabled", True) is not True:
            self.show_bubble("请先启用长期记忆，再启用向量语义检索。", 4000)
            return
        candidate = dict(self.settings)
        candidate["embedding_enabled"] = True
        embedder = build_embedder_from_config(candidate)
        if embedder is None:
            self.show_bubble(
                "请先在「Embedding 设置…」中填写有效的 Base URL、模型和单独的 API Key。", 6000
            )
            return
        self.settings["embedding_enabled"] = True
        save_config(self.settings)
        self.memory_store.configure_embedding(
            embedder,
            min_similarity=float(
                self.settings.get(
                    "embedding_min_similarity", DEFAULT_EMBEDDING_MIN_SIMILARITY
                )
            ),
        )
        log_event(f"config updated: embedding_enabled=True model={embedder.model_id}")
        try:
            missing = self.memory_store.missing_embedding_count()
        except Exception:
            missing = 0
        self.show_bubble(
            f"向量语义检索已开启；正在后台为 {missing} 条记忆生成向量。"
            if missing > 0
            else "向量语义检索已开启。",
            5000,
        )
        self.start_embedding_backfill("enabled")

    def open_memory_book(self) -> None:
        if self.memory_store is None:
            self.show_bubble("记忆存储不可用，无法打开记忆簿。", 5000)
            return
        dialog = MemoryBookDialog(self.memory_store, self)
        dialog.exec()
        log_event("memory book closed")

    def set_memory_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled and self.memory_store is None:
            self.show_bubble("长期记忆不可用：数据库未能打开。", 5000)
            return
        self.settings["memory_enabled"] = enabled
        save_config(self.settings)
        log_event(f"config updated: memory_enabled={enabled}")
        if enabled:
            if self.memory_store is not None:
                self._catchup_turn_cutoff = self.memory_store.latest_turn_id()
            self.memory_idle_timer.start()
            QTimer.singleShot(MEMORY_STARTUP_DELAY_MS, self.startup_memory_consolidation)
            self.show_bubble("长期记忆已开启。", 3000)
        else:
            self.memory_idle_timer.stop()
            self.memory_retry_timer.stop()
            self.show_bubble(
                "长期记忆已暂停：不再写入或检索，原有记忆仍保留在记忆簿里。", 4500
            )

    def try_start_reply_speech(self) -> None:
        if self.pending_reply is None or not self.ready or self.busy or self.playing:
            return
        display_text, speech_text, tone, motion = self.pending_reply
        self.pending_reply = None
        if not str(speech_text).strip():
            # Malformed provider response: never leave the empty typing
            # cursor (and no hide timer) on screen forever.
            self.speech_chunks = []
            self.speech_display_spans = []
            self.speech_chunk_index = 0
            self.typing_mode = False
            self.canvas.set_tone_face("平静")
            self.show_bubble(display_text or "……", 8000)
            log_event("empty speech text; showing reply text without TTS")
            return
        self.speech_chunks = split_for_speech(speech_text)
        self.speech_display_spans = display_spans_for_speech(len(display_text), self.speech_chunks)
        self.speech_chunk_index = 0
        self.speech_tone = tone
        self.speech_motion = motion
        log_event(
            f"reply split into {len(self.speech_chunks)} speech chunks "
            f"(lengths={[len(c) for c in self.speech_chunks]} "
            f"display_spans={self.speech_display_spans})"
        )
        self.speak_current_chunk()

    def speak_current_chunk(self) -> None:
        if not self.speech_chunks or self.speech_chunk_index >= len(self.speech_chunks):
            return
        chunk = self.speech_chunks[self.speech_chunk_index]
        tag, caption = TONE_PRESETS.get(self.speech_tone, TONE_PRESETS["平静"])
        if self.speech_chunk_index == 0:
            self.pending_motion = self.speech_motion
        else:
            self.pending_motion = "Talk"
        log_event(
            f"speaking chunk {self.speech_chunk_index + 1}/{len(self.speech_chunks)} "
            f"chars={len(chunk)} motion={self.pending_motion}"
        )
        self.start_saying(f"{tag} {chunk}", caption)

    def on_worker_loading(self, _msg: dict) -> None:
        log_event("TTS worker loading")

    def on_worker_ready(self, msg: dict) -> None:
        self.ready = True
        log_event(f"worker ready: {msg}")
        if self.allow_greeting and not self.greeted:
            self.greeted = True
            self.last_reply = (
                DEFAULT_BUBBLE_TEXT_ZH
                if self.settings.get("reply_language") == "zh"
                else DEFAULT_BUBBLE_TEXT
            )
            self.begin_typing(self.last_reply)
            # The voice stays in Japanese even when the bubble is Chinese.
            self.speech_chunks = [DEFAULT_BUBBLE_TEXT]
            self.speech_display_spans = [(0, len(self.last_reply))]
            self.speech_chunk_index = 0
            self.speech_tone = "平静"
            self.speech_motion = "Talk"
            self.pending_motion = "Talk"
            self.start_saying(DEFAULT_TEXT, DEFAULT_CAPTION)
        elif self.pending_reply is not None and not self.busy:
            self.try_start_reply_speech()

    def start_saying(self, text: str, caption: str) -> None:
        if self.busy:
            return
        self.busy = True
        # Never let a previous chunk's linger timer hide the bubble while the
        # next chunk is still being synthesized.
        self.bubble_timer.stop()
        try:
            RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            req_id = self.tts.say(text, caption, TTS_WAV)
            log_event(f"sent {req_id} chars={len(text)} caption_chars={len(caption)} motion={self.pending_motion}")
        except Exception as exc:
            self.busy = False
            self.show_bubble(f"TTS 提交失败：{exc}", 8000)
            log_event(f"TTS submit exception: {type(exc).__name__}: {exc}")

    def on_tts_result(self, msg: dict) -> None:
        path = Path(msg.get("path", str(TTS_WAV)))
        try:
            data, sr = sf.read(str(path), dtype="float32", always_2d=False)
            if data.ndim > 1:
                mono = data.mean(axis=1)
                playback = data
            else:
                mono = data
                playback = data
            self.audio = np.ascontiguousarray(playback, dtype=np.float32)
            self.audio_sr = int(sr)
            self.envelope, self.envelope_step = self.make_envelope(mono, sr)
            self.play_duration = float(len(mono) / sr)
            play_wall_start = time.perf_counter()
            self._sd_stream = None
            self.output_latency = 0.0
            try:
                sd.stop()
                sd.play(self.audio, samplerate=self.audio_sr, blocking=False)
                self._sd_stream = sd.get_stream()
                try:
                    self.output_latency = max(0.0, float(self._sd_stream.latency))
                except Exception:
                    self.output_latency = 0.0
            except Exception as exc:
                self.show_bubble(f"播放失败：{type(exc).__name__}: {exc}")
                log_event(f"sounddevice playback failed: {type(exc).__name__}: {exc}")
            # Align mouth/typewriter time with the sound that actually reaches
            # the speakers; the default high-latency device may buffer ~0.16s.
            self.play_start = play_wall_start + self.output_latency
            self.playing = True
            self.canvas.start_talk(self.pending_motion)
            self.update_typewriter_progress()
            # Keep the bubble visible through generation/playback of *all*
            # chunks.  The linger timer starts only after the final chunk ends.
            self.bubble_timer.stop()
            if self.typing_mode and not self.bubble.isVisible():
                self.bubble.show()
                self.bubble.raise_()
            log_event(
                f"TTS result id={msg.get('id')} duration={self.play_duration:.3f} "
                f"elapsed={msg.get('elapsed')} env_frames={len(self.envelope)} "
                f"env_max={float(self.envelope.max()) if len(self.envelope) else 0:.3f} "
                f"motion={self.pending_motion} latency={self.output_latency:.3f} "
                f"raw_peak={msg.get('raw_peak')} gain={msg.get('gain')} peak_after={msg.get('peak_after')}"
            )
        except Exception as exc:
            self.busy = False
            self.show_bubble(f"读取合成结果失败：{exc}", 8000)
            log_event(f"TTS result handling failed: {type(exc).__name__}: {exc}")

    @staticmethod
    def make_envelope(mono: np.ndarray, sr: int, step_seconds: float = 0.025) -> tuple[np.ndarray, float]:
        hop = max(1, int(round(sr * step_seconds)))
        count = int(math.ceil(len(mono) / hop))
        if count <= 0:
            return np.zeros(1, dtype=np.float32), step_seconds
        padded = np.zeros(count * hop, dtype=np.float32)
        padded[: len(mono)] = mono
        frames = padded.reshape(count, hop)
        rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
        ref = float(np.percentile(rms, 95))
        if ref < 1e-5:
            return np.zeros(count, dtype=np.float32), hop / sr
        normalized = np.clip((rms / ref - 0.035) / 0.82, 0.0, 1.0) ** 0.75
        smoothed = np.empty_like(normalized, dtype=np.float32)
        level = 0.0
        for i, value in enumerate(normalized):
            coeff = 0.68 if value > level else 0.25
            level += coeff * (float(value) - level)
            smoothed[i] = level
        return smoothed, hop / sr

    def on_tick(self) -> None:
        if not self.playing:
            return
        t = time.perf_counter() - self.play_start
        idx = int(t / self.envelope_step)
        if self.envelope is not None and 0 <= idx < len(self.envelope):
            self.canvas.mouth = float(self.envelope[idx])
        else:
            self.canvas.mouth = 0.0
        self.update_typewriter_progress(t)
        end_ready = False
        if t >= self.play_duration + 0.025:
            stream_active = False
            if self._sd_stream is not None:
                try:
                    stream_active = bool(self._sd_stream.active)
                except Exception:
                    stream_active = False
            if not stream_active:
                end_ready = True
            elif t >= self.play_duration + 2.0:
                # Never leave the pet stuck busy if the driver reports a
                # lingering stream; this is only a last-resort fallback.
                log_event("playback drain timeout; stopping audio stream")
                try:
                    sd.stop()
                except Exception:
                    pass
                end_ready = True
        if end_ready:
            self.playing = False
            self.canvas.mouth = 0.0
            self._sd_stream = None
            self.canvas.stop_talk()
            self.busy = False
            log_event("playback finished")
            if self.speech_chunks and self.speech_chunk_index + 1 < len(self.speech_chunks):
                self.speech_chunk_index += 1
                self.speak_current_chunk()
            else:
                # Guard against a frame where the playback clock ends just
                # before the last typewriter update.
                if self.typing_mode and self.typing_full_text and self.typing_revealed < len(self.typing_full_text):
                    self.typing_revealed = len(self.typing_full_text)
                    self.bubble.set_base_text(self.typing_full_text, reset_blink=False)
                    self._fit_bubble_height()
                if self.speech_chunks:
                    log_event(f"all speech chunks finished ({len(self.speech_chunks)})")
                self.typing_mode = False
                self.speech_chunks = []
                self.speech_display_spans = []
                self.speech_chunk_index = 0
                self.canvas.set_tone_face(
                    self.pending_reply[2] if self.pending_reply is not None else "平静"
                )
                if self.bubble.isVisible():
                    self.bubble_timer.start(
                        self._bubble_linger_override_ms
                        if self._bubble_linger_override_ms is not None
                        else self.bubble_linger_ms
                    )
                self.try_start_reply_speech()

    def update_typewriter_progress(self, t: float | None = None) -> None:
        """Reveal the reply in step with actual TTS playback progress."""
        if not self.typing_mode or not self.speech_chunks:
            return
        idx = min(self.speech_chunk_index, len(self.speech_chunks) - 1)
        span_start, span_end = (
            self.speech_display_spans[idx]
            if idx < len(self.speech_display_spans)
            else (0, len(self.typing_full_text))
        )
        if t is None:
            if not self.playing or self.play_duration <= 0:
                return
            t = max(0.0, time.perf_counter() - self.play_start)
        fraction = min(1.0, max(0.0, t / self.play_duration)) if self.play_duration > 0 else 1.0
        revealed = span_start + int((span_end - span_start) * fraction)
        if revealed > self.typing_revealed:
            self.typing_revealed = revealed
            self.bubble.set_base_text(self.typing_full_text[:revealed], reset_blink=False)
            self._fit_bubble_height()

    def on_tts_error(self, message: str) -> None:
        self.busy = False
        self.speech_chunks = []
        self.speech_display_spans = []
        self.speech_chunk_index = 0
        self.pending_reply = None
        self.show_bubble(f"TTS 错误：{message[:140]}", 8000)
        log_event(f"TTS worker error shown: {message[:300]}")

    def on_worker_exited(self, code: int) -> None:
        log_event(f"worker exited code={code}")
        if self._closing:
            return
        # Any unexpected exit (including a zero exit code) ends the current
        # TTS job.  Reset the whole speech state so the pet cannot stay stuck
        # in busy=True.
        self.ready = False
        self.busy = False
        self.typing_mode = False
        self.speech_chunks = []
        self.speech_display_spans = []
        self.speech_chunk_index = 0
        self.pending_reply = None
        if self.playing:
            self.playing = False
            self.canvas.mouth = 0.0
            self._sd_stream = None
            try:
                sd.stop()
            except Exception:
                pass
            self.canvas.stop_talk()
        if self.isVisible():
            self.show_bubble(f"TTS 进程退出了（{code}）", 8000)

    def build_context_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setStyleSheet(PET_MENU_STYLE)
        has_key = bool(str(self.settings.get("api_key", "")).strip())
        provider_label = (
            "DeepSeek"
            if llm_compat.current_provider() == llm_compat.PROVIDER_DEEPSEEK
            else "OpenAI 兼容"
        )
        state = QAction(
            f"{provider_label} · {llm_compat.current_model()} · "
            f"API Key {'已配置' if has_key else '未配置'}",
            menu,
        )
        state.setEnabled(False)
        menu.addAction(state)
        menu.addSeparator()
        if self.agent_busy:
            stop_agent_action = QAction("停止当前电脑任务", menu)
            stop_agent_action.triggered.connect(self.request_agent_stop)
            menu.addAction(stop_agent_action)
            menu.addSeparator()
        feishu_tasks_menu = menu.addMenu("飞书任务")
        feishu_tasks_menu.setStyleSheet(menu.styleSheet())
        task_count = self._count_my_feishu_tasks()
        view_tasks_action = QAction(
            f"查看未完成任务…（{task_count}）", feishu_tasks_menu
        )
        view_tasks_action.triggered.connect(self.show_feishu_tasks)
        feishu_tasks_menu.addAction(view_tasks_action)
        sync_tasks_action = QAction("立即同步任务", feishu_tasks_menu)
        sync_tasks_action.setEnabled(not self.feishu_task_worker.busy)
        sync_tasks_action.triggered.connect(
            lambda checked=False: self.sync_feishu_tasks(reason="manual")
        )
        feishu_tasks_menu.addAction(sync_tasks_action)

        features_menu = menu.addMenu("功能")
        features_menu.setStyleSheet(menu.styleSheet())
        screen_awareness_menu = features_menu.addMenu("屏幕感知")
        screen_awareness_menu.setStyleSheet(menu.styleSheet())
        proactive_on = (
            self.settings.get("screen_awareness_proactive", True) is True
        )
        screen_status = QAction(
            f"每 {self._screen_awareness_interval_minutes()} 分钟观察全屏 · "
            f"主动搭话{'开' if proactive_on else '关'}",
            screen_awareness_menu,
        )
        screen_status.setEnabled(False)
        screen_awareness_menu.addAction(screen_status)
        screen_toggle = QAction("启用屏幕感知", screen_awareness_menu)
        screen_toggle.setCheckable(True)
        screen_toggle.setChecked(
            self.settings.get("screen_awareness_enabled", True) is True
        )
        screen_toggle.triggered.connect(self.set_screen_awareness_enabled)
        screen_awareness_menu.addAction(screen_toggle)
        proactive_toggle = QAction("观察后主动搭话", screen_awareness_menu)
        proactive_toggle.setCheckable(True)
        proactive_toggle.setChecked(proactive_on)
        proactive_toggle.setEnabled(
            self.settings.get("screen_awareness_enabled", True) is True
        )
        proactive_toggle.triggered.connect(self.set_screen_awareness_proactive)
        screen_awareness_menu.addAction(proactive_toggle)
        screen_settings_action = QAction("屏幕感知设置…", screen_awareness_menu)
        screen_settings_action.triggered.connect(self.open_screen_awareness_settings)
        screen_awareness_menu.addAction(screen_settings_action)

        features_menu.addSeparator()
        memory_menu = features_menu.addMenu("长期记忆")
        memory_menu.setStyleSheet(menu.styleSheet())
        memory_enabled = self.settings.get("memory_enabled", True) is True
        active_count = 0
        pending_count = 0
        embedding_stats: dict = {}
        if self.memory_store is not None:
            try:
                active_count = self.memory_store.memory_counts()["active"]
                pending_count = self.memory_store.unconsolidated_count()
                embedding_stats = self.memory_store.embedding_stats()
                memory_problem = ""
            except Exception as exc:
                memory_problem = type(exc).__name__
        else:
            memory_problem = "数据库未能打开"
        book_action = QAction(f"记忆簿…（有效 {active_count} 条）", memory_menu)
        book_action.setEnabled(self.memory_store is not None and not memory_problem)
        book_action.triggered.connect(self.open_memory_book)
        memory_menu.addAction(book_action)
        toggle_memory = QAction("启用长期记忆", memory_menu)
        toggle_memory.setCheckable(True)
        toggle_memory.setChecked(memory_enabled and self.memory_store is not None)
        toggle_memory.setEnabled(self.memory_store is not None and not memory_problem)
        toggle_memory.triggered.connect(self.set_memory_enabled)
        memory_menu.addAction(toggle_memory)
        organize_action = QAction(
            f"立即整理待整理对话（{pending_count} 条）", memory_menu
        )
        organize_action.setEnabled(
            memory_enabled
            and has_key
            and not memory_problem
            and pending_count >= 2
            and self.memory_consolidator is not None
            and not self.memory_consolidator.busy
        )
        organize_action.triggered.connect(
            lambda checked=False: self.request_memory_consolidation("manual")
        )
        memory_menu.addAction(organize_action)

        memory_menu.addSeparator()
        embedding_menu = memory_menu.addMenu("向量语义检索")
        embedding_menu.setStyleSheet(menu.styleSheet())
        embedding_active = (
            memory_enabled
            and self.memory_store is not None
            and self.memory_store.embedder is not None
            and self.settings.get("embedding_enabled", False) is True
        )
        toggle_embedding = QAction("启用向量语义检索", embedding_menu)
        toggle_embedding.setCheckable(True)
        toggle_embedding.setChecked(embedding_active)
        toggle_embedding.setEnabled(
            memory_enabled and self.memory_store is not None and not memory_problem
        )
        toggle_embedding.triggered.connect(self.set_embedding_enabled)
        embedding_menu.addAction(toggle_embedding)
        embedding_settings_action = QAction("Embedding 设置…", embedding_menu)
        embedding_settings_action.setEnabled(
            self.memory_store is not None and not memory_problem
        )
        embedding_settings_action.triggered.connect(self.open_embedding_settings)
        embedding_menu.addAction(embedding_settings_action)
        missing_vectors = int(embedding_stats.get("missing") or 0)
        index_action = QAction(
            "补全向量索引（{0}/{1}）".format(
                int(embedding_stats.get("embedded") or 0),
                int(embedding_stats.get("active") or 0),
            )
            if embedding_active
            else "补全向量索引",
            embedding_menu,
        )
        index_action.setEnabled(
            embedding_active
            and missing_vectors > 0
            and self.embedding_backfill_worker is not None
            and not self.embedding_backfill_worker.busy
        )
        index_action.triggered.connect(
            lambda checked=False: self.start_embedding_backfill("manual")
        )
        embedding_menu.addAction(index_action)

        settings_menu = menu.addMenu("设置")
        settings_menu.setStyleSheet(menu.styleSheet())
        conversation_settings_action = QAction("对话 / 任务配置…", settings_menu)
        conversation_settings_action.triggered.connect(
            self.open_conversation_task_settings
        )
        settings_menu.addAction(conversation_settings_action)
        settings_menu.addSeparator()
        feishu_settings_action = QAction("飞书工作区设置…", settings_menu)
        feishu_settings_action.triggered.connect(self.open_feishu_work_settings)
        settings_menu.addAction(feishu_settings_action)
        autostart_action = QAction("开机自动启动", settings_menu)
        autostart_action.setCheckable(True)
        autostart_action.setChecked(autostart.is_enabled())
        autostart_action.triggered.connect(self.set_autostart_enabled)
        settings_menu.addAction(autostart_action)

        menu.addSeparator()
        quit_action = QAction("退出", menu)
        quit_action.triggered.connect(self.quit_application)
        menu.addAction(quit_action)
        return menu

    def show_context_menu(self) -> None:
        menu = self.build_context_menu()
        menu.exec(QCursor.pos())
        menu.deleteLater()

    def open_conversation_task_settings(self) -> None:
        dialog = ConversationTaskSettingsDialog(
            self.settings,
            has_trace=self._agent_trace_dialog is not None,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        if not values:
            return
        old_key = str(self.settings.get("api_key", "")).strip()
        new_key = str(values.get("api_key") or "").strip()
        if new_key:
            self.settings["api_key"] = new_key
        self.settings["llm_provider"] = llm_compat.normalize_provider(
            values.get("llm_provider")
        )
        self.settings["llm_base_url"] = str(
            values.get("llm_base_url") or llm_compat.DEFAULT_BASE_URL
        ).strip()
        self.settings["llm_model"] = str(
            values.get("llm_model") or llm_compat.DEFAULT_MODEL
        ).strip()
        self.settings["thinking_level"] = str(values.get("thinking_level") or "high")
        self.settings["reply_language"] = str(values.get("reply_language") or "ja")
        self.settings["web_search_enabled"] = bool(values.get("web_search_enabled"))
        self.settings["agent_show_reasoning"] = bool(values.get("agent_show_reasoning"))
        self.settings["agent_full_permission"] = bool(
            values.get("agent_full_permission")
        )
        save_config(self.settings)
        log_event(
            "config updated: conversation/task settings "
            f"api_key_changed={new_key != old_key and bool(new_key)} "
            f"llm_provider={self.settings['llm_provider']} "
            f"llm_model={self.settings['llm_model']} "
            f"thinking_level={self.settings['thinking_level']} "
            f"reply_language={self.settings['reply_language']} "
            f"web_search_enabled={self.settings['web_search_enabled']} "
            f"agent_show_reasoning={self.settings['agent_show_reasoning']} "
            f"agent_full_permission={self.settings['agent_full_permission']}"
        )
        if new_key and new_key != old_key and self.settings.get("memory_enabled", True) is True:
            self.request_memory_consolidation("api_key_updated")
        if self.settings["agent_show_reasoning"] and self.agent_busy:
            self.show_agent_trace()
        if dialog.view_trace_requested:
            self.show_agent_trace()
        self.show_bubble("对话 / 任务配置已保存。", 3000)

    def prompt_api_key(self) -> None:
        has_key = bool(str(self.settings.get("api_key", "")).strip())
        label = (
            "已配置 API Key。\n输入新的 Key 将覆盖旧值；留空取消。\n只保存在本机 desktop_pet/config.json："
            if has_key
            else "请输入 LLM API Key（只保存在本机 desktop_pet/config.json）："
        )
        text, ok = QInputDialog.getText(
            self,
            "LLM API Key",
            label,
            QLineEdit.EchoMode.Password,
            "",
        )
        if not ok:
            return
        key = text.strip()
        if not key:
            self.show_bubble("API Key 未更改。", 2200)
            return
        self.settings["api_key"] = key
        save_config(self.settings)
        self.show_bubble("API Key 已保存。", 3000)
        log_event("config updated: api_key=<hidden>")
        # A previously pending batch may have been waiting for a valid key.
        if self.settings.get("memory_enabled", True) is True:
            self.request_memory_consolidation("api_key_updated")

    def set_thinking_level(self, level: str) -> None:
        if level not in THINKING_LEVELS:
            return
        self.settings["thinking_level"] = level
        save_config(self.settings)
        log_event(f"config updated: thinking_level={level}")
        self.show_bubble(f"思考等级已设为：{THINKING_LEVELS[level][0]}", 2200)

    def set_reply_language(self, language: str) -> None:
        if language not in REPLY_LANGUAGES:
            return
        self.settings["reply_language"] = language
        save_config(self.settings)
        log_event(f"config updated: reply_language={language}")
        self.show_bubble(f"输出语言已设为：{REPLY_LANGUAGES[language]}", 3000)

    def set_web_search_enabled(self, enabled: bool) -> None:
        value = bool(enabled)
        self.settings["web_search_enabled"] = value
        save_config(self.settings)
        log_event(f"config updated: web_search_enabled={value}")
        self.show_bubble("联网搜索已开启。" if value else "联网搜索已关闭。", 2500)

    def set_agent_show_reasoning(self, enabled: bool) -> None:
        value = bool(enabled)
        self.settings["agent_show_reasoning"] = value
        save_config(self.settings)
        log_event(f"config updated: agent_show_reasoning={value}")
        if value and self.agent_busy:
            self.show_agent_trace()
        if not self.agent_busy:
            self.show_bubble(
                "已开启模型思维过程显示（调试）；任务过程中仍会显示步骤简述。"
                if value
                else "已关闭模型思维过程显示；任务过程中只显示步骤简述。",
                3600,
            )

    def set_feishu_bubble_level(self, level: str) -> None:
        if level not in FEISHU_REMINDER_LEVELS:
            return
        self.settings["feishu_bubble_level"] = level
        save_config(self.settings)
        # Drop queued bubble reminders that no longer meet the threshold.
        self._work_reminders = [
            reminder
            for reminder in self._work_reminders
            if self._work_reminder_allowed(str(reminder.get("urgency") or ""))
        ]
        log_event(f"config updated: feishu_bubble_level={level}")
        self.show_bubble(
            f"飞书气泡提醒等级已设为：{FEISHU_REMINDER_LEVELS[level][0]}", 2500
        )

    def set_feishu_voice_level(self, level: str) -> None:
        if level not in FEISHU_REMINDER_LEVELS:
            return
        self.settings["feishu_voice_level"] = level
        save_config(self.settings)
        log_event(f"config updated: feishu_voice_level={level}")
        self.show_bubble(
            f"飞书语音播报等级已设为：{FEISHU_REMINDER_LEVELS[level][0]}", 2500
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._tray_icon is not None and not self._allow_quit:
            event.ignore()
            self.hide_to_tray()
            return
        log_event("closing pet window")
        self._closing = True
        if self.agent_controller is not None and self.agent_busy:
            try:
                self.agent_controller.request_stop()
            except Exception:
                pass
        self._close_agent_confirmation_dialog()
        if self._agent_trace_dialog is not None:
            try:
                self._agent_trace_dialog.close()
            except Exception:
                pass
        browser_session = self._agent_browser_session
        self._agent_browser_session = None
        if browser_session is not None:
            try:
                browser_session.close()
            except Exception:
                pass
        if self._tray_icon is not None:
            self._tray_icon.hide()
        self.tick_timer.stop()
        self._screen_awareness_timer.stop()
        self._user_foreground_timer.stop()
        if self._document_bubble is not None:
            try:
                self._document_bubble.close()
            except Exception:
                pass
        self.memory_idle_timer.stop()
        self.memory_retry_timer.stop()
        if self.input_panel is not None:
            try:
                self.input_panel.close()
            except Exception:
                pass
        try:
            sd.stop()
        except Exception:
            pass
        try:
            self.tts.stop()
        except Exception:
            pass
        super().closeEvent(event)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Amadeus minimal desktop pet")
    parser.add_argument("--model", choices=["mf", "base"], default="mf")
    parser.add_argument("--avatar", choices=sorted(AVATARS), default="amadeus")
    parser.add_argument("--no-greeting", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    log_event(f"app start args={vars(args)}")
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
            sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
        except Exception:
            pass

    live2d.init()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Amadeus Desktop Pet")
    icon = QIcon(str(APP_ICON))
    if icon.isNull():
        log_event(f"app icon missing or unreadable path={APP_ICON}")
    else:
        app.setWindowIcon(icon)
    avatar = AVATARS[args.avatar]
    canvas = Live2DCanvas(
        avatar["model_json"],
        avatar["talk_motion"],
        avatar["view_scale"],
        avatar["view_offset"],
    )
    window = PetWindow(
        args.model,
        not args.no_greeting,
        canvas,
        avatar["window_size"],
        avatar.get("canvas_height", 131),
    )
    app.aboutToQuit.connect(live2d.dispose)
    window.show()
    tray_ready = window.setup_tray_icon()
    if tray_ready:
        app.setQuitOnLastWindowClosed(False)
    window.start_screen_awareness_timer()
    window.start_feishu_task_startup()
    canvas.setFocus()
    work_bridge = WorkReminderBridge()
    work_bridge.reminderReady.connect(window.on_work_reminder)

    def on_feishu_poll(_report) -> None:
        # Runs on the watcher thread.  DeepSeek/HTTP is okay here; the GUI is
        # notified only through the queued Qt signal above.
        api_key = str(window.settings.get("api_key", "")).strip()
        if not api_key:
            return
        if window.settings.get("feishu_task_triage_enabled", True) is not True:
            return
        doc_message_ids: set[str] = set()
        try:
            digests = DocumentDigestPipeline(
                WORKSPACE_DIR, api_key=api_key, log_fn=log_event
            ).process_inbox(max_documents=2)
        except Exception as exc:
            # A document problem must not block normal message triage.
            log_event(
                f"feishu doc digest pipeline failed: {type(exc).__name__}: {str(exc)[:300]}"
            )
            digests = []
        for digest in digests:
            doc_message_ids.update(digest.message_ids)
            work_bridge.reminderReady.emit(digest.as_dict())
        if digests:
            log_event(f"feishu doc digests new={len(digests)}")
        results = WorkPipeline(WORKSPACE_DIR, api_key=api_key).process_pending(
            max_groups=3
        )
        if results:
            log_event(
                "feishu work triage processed="
                f"{len(results)} urgencies={','.join(result.urgency for result in results)}"
            )
        for result in results:
            if any(mid in doc_message_ids for mid in result.message_ids):
                log_event("feishu work generic reminder skipped for summarized document message")
                continue
            # The window applies the current right-click reminder threshold
            # in its main thread, so changing it takes effect immediately.
            work_bridge.reminderReady.emit(result.as_dict())

    work_watch = None
    try:
        WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
        work_interval = float(
            window.settings.get(
                "feishu_poll_interval_seconds", WORK_WATCH_INTERVAL_SECONDS
            )
        )
        work_watch = FeishuWatchLoop(
            FeishuWatcher(WORKSPACE_DIR),
            interval_seconds=work_interval,
            log_fn=log_event,
            on_poll=on_feishu_poll,
        )
        window.work_watch = work_watch
        work_watch.start()
        app.aboutToQuit.connect(work_watch.stop)
        log_event(
            f"feishu work watch started interval={work_watch.interval_seconds:g}s "
            f"read_only=true workspace={WORKSPACE_DIR}"
        )
    except Exception as exc:
        log_event(f"feishu work watch start failed: {type(exc).__name__}: {exc}")
    log_event(
        f"window shown geometry={window.geometry().getRect()} avatar={args.avatar} "
        f"canvas_geometry={canvas.geometry().getRect()} model_path={avatar['model_json']}"
    )
    raise SystemExit(app.exec())


if __name__ == "__main__":
    main()
