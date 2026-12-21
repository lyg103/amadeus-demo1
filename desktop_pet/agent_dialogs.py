"""Dialogue shown when an agent tool needs explicit one-time confirmation."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class AgentConfirmationDialog(QDialog):
    def __init__(self, payload: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.payload = dict(payload or {})
        self.setWindowTitle("Amadeus 电脑任务确认")
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setMinimumWidth(620)
        self.setStyleSheet(
            """
            QDialog { background-color: #121110; color: #F7C686; }
            QLabel { color: #D6965C; }
            QLabel#agentTitle { color: #E87A24; font-family: Consolas; font-size: 15px; font-weight: 700; letter-spacing: 1px; }
            QLabel#agentStep { color: #9a8066; font-size: 11px; }
            QLabel#agentRisk { color: #ff9a7a; font-weight: 700; }
            QLabel#agentNote { color: #9a8066; font-size: 11px; }
            QPlainTextEdit { background-color: #0e0d0c; color: #FFD7A1; border: 1px solid #4a3520; border-radius: 3px; padding: 6px; }
            QPushButton { background-color: #2a1c10; color: #F7C686; border: 1px solid #8a5422; padding: 7px 18px; border-radius: 3px; }
            QPushButton:hover { border-color: #E87A24; background-color: #382414; }
            QPushButton#agentDeny { border-color: #7a3434; }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)
        title = QLabel("AMADEUS // CONFIRM ACTION", self)
        title.setObjectName("agentTitle")
        layout.addWidget(title)
        display = str(
            self.payload.get("display_name") or self.payload.get("tool") or "未知操作"
        )
        self.tool_label = QLabel(display, self)
        self.tool_label.setStyleSheet("font-size: 16px; font-weight: 700; color: #FFD7A1;")
        layout.addWidget(self.tool_label)
        step = self.payload.get("step")
        risk = str(self.payload.get("risk") or "")
        meta = f"任务步骤 {step}" if step is not None else "当前任务"
        if risk:
            risk_text = {"high": "高风险", "low": "低风险", "read": "只读"}.get(
                risk, risk
            )
            meta += f" · {risk_text}"
        step_label = QLabel(meta, self)
        step_label.setObjectName("agentStep")
        layout.addWidget(step_label)
        risk_label = QLabel("需要你的明确允许后才能继续", self)
        risk_label.setObjectName("agentRisk")
        layout.addWidget(risk_label)
        reason = str(self.payload.get("reason") or "").strip()
        if reason:
            reason_label = QLabel("风险判断：" + reason[:300], self)
            reason_label.setWordWrap(True)
            reason_label.setStyleSheet("color: #D9A36F; font-size: 12px;")
            layout.addWidget(reason_label)
        preview = QPlainTextEdit(self)
        preview.setReadOnly(True)
        preview.setPlainText(str(self.payload.get("preview") or ""))
        preview.setFixedHeight(160)
        preview.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        layout.addWidget(preview)
        note = QLabel(
            "此确认只对本次操作有效。允许后才会执行；拒绝、关闭或超时后，当前任务会停止。",
            self,
        )
        note.setObjectName("agentNote")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        deny = QPushButton("拒绝", self)
        deny.setObjectName("agentDeny")
        allow = QPushButton("允许一次", self)
        allow.setAutoDefault(False)
        deny.setAutoDefault(False)
        deny.clicked.connect(self.reject)
        allow.clicked.connect(self.accept)
        buttons.addWidget(deny)
        buttons.addWidget(allow)
        layout.addLayout(buttons)
        deny.setDefault(True)
        deny.setFocus()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        # Enter only activates the focused button. Default deny is deliberate.
        super().keyPressEvent(event)


class AgentTraceDialog(QDialog):
    """Live transcript of model reasoning, tool calls and their results."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Amadeus 电脑任务过程")
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.resize(660, 580)
        self.setStyleSheet(
            """
            QDialog { background-color: #121110; color: #F7C686; }
            QLabel { color: #D6965C; }
            QLabel#traceTitle { color: #E87A24; font-family: Consolas; font-size: 15px; font-weight: 700; letter-spacing: 1px; }
            QLabel#traceHint { color: #9a8066; font-size: 11px; }
            QPlainTextEdit { background-color: #0e0d0c; color: #D9B78D; border: 1px solid #4a3520; border-radius: 3px; padding: 8px; font-family: Consolas, "Microsoft YaHei"; font-size: 12px; }
            QPushButton { background-color: #2a1c10; color: #F7C686; border: 1px solid #8a5422; padding: 5px 14px; border-radius: 3px; }
            QPushButton:hover { border-color: #E87A24; background-color: #382414; }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)
        title = QLabel("AMADEUS // TASK TRACE", self)
        title.setObjectName("traceTitle")
        layout.addWidget(title)
        hint = QLabel(
            "这里显示模型返回的完整 reasoning（需先开启“显示模型思维过程（调试）”）、工具调用和结果；关闭窗口不会停止任务。",
            self,
        )
        hint.setObjectName("traceHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.editor = QPlainTextEdit(self)
        self.editor.setReadOnly(True)
        self.editor.setPlaceholderText("任务开始后，这里会实时显示模型的思考与工具执行过程。")
        layout.addWidget(self.editor, 1)
        self._thinking_open = False

    def _append_line(self, text: str = "") -> None:
        self.editor.appendPlainText(str(text))
        self.editor.ensureCursorVisible()

    def _end_thinking(self) -> None:
        if self._thinking_open:
            self.editor.moveCursor(QTextCursor.MoveOperation.End)
            self.editor.insertPlainText("\n")
            self.editor.ensureCursorVisible()
            self._thinking_open = False

    def begin_task(self, goal: str) -> None:
        self.editor.clear()
        self._thinking_open = False
        self._append_line("任务目标：" + str(goal or "").strip())
        self._append_line("")
        self.setWindowTitle("Amadeus 电脑任务过程 · 运行中")

    def begin_step(self, step: int, max_steps: int = 0) -> None:
        self._end_thinking()
        total = f" / {max_steps}" if max_steps else ""
        self._append_line(f"── 第 {step}{total} 步 ──")
        self._thinking_open = False

    def append_reasoning(self, delta: str) -> None:
        if not delta:
            return
        if not self._thinking_open:
            self._append_line("── 模型思维过程（调试）──")
            self._thinking_open = True
        self.editor.moveCursor(QTextCursor.MoveOperation.End)
        self.editor.insertPlainText(str(delta))
        self.editor.ensureCursorVisible()

    def append_tool(self, display_name: str) -> None:
        self._end_thinking()
        self._append_line(f"▶ 调用工具：{display_name}")

    def append_tool_result(self, name: str, ok: bool, summary: str = "") -> None:
        self._end_thinking()
        mark = "✓" if ok else "✗"
        self._append_line(
            f"{mark} 工具返回：{name}（{'成功' if ok else '失败或异常'}）"
        )
        clean_summary = " ".join(str(summary or "").split())[:300]
        if clean_summary:
            self._append_line("  " + clean_summary)

    def append_confirmation_requested(self, display_name: str, reason: str = "") -> None:
        self._end_thinking()
        text = f"⚠ 需要你确认：{display_name}"
        if reason:
            text += " — " + str(reason)[:200]
        self._append_line(text)

    def append_confirmation_resolved(self, approved: bool, resolved: bool) -> None:
        if not resolved:
            return
        self._end_thinking()
        self._append_line("  ↳ 你的选择：允许一次" if approved else "  ↳ 你的选择：拒绝")

    def append_final(self, status: str, reply: str = "") -> None:
        self._end_thinking()
        labels = {
            "completed": "完成",
            "stopped": "已停止",
            "denied": "已拒绝",
            "timeout": "超时",
            "confirmation_timeout": "确认超时",
            "max_steps": "达到步数上限",
            "error": "出错",
        }
        self._append_line("")
        self._append_line("── 任务结束：" + labels.get(status, status) + " ──")
        if reply:
            self._append_line(str(reply)[:3000])
        self.setWindowTitle("Amadeus 电脑任务过程 · 已结束")
