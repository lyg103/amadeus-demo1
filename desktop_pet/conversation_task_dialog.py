"""Unified dialog for normal-chat and desktop-task settings."""
from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import llm_compat
from deepseek_client import REPLY_LANGUAGES, THINKING_LEVELS
from screen_awareness import SCREEN_DIALOG_STYLE

CONVERSATION_DIALOG_STYLE = SCREEN_DIALOG_STYLE + """
QComboBox {
    background-color: #0e0d0c; color: #F7C686; border: 1px solid #4a3520;
    border-radius: 3px; padding: 5px 7px; min-width: 180px;
}
QComboBox QAbstractItemView {
    background-color: #1a140f; color: #F7C686; selection-background-color: #5a3215;
}
QLabel#taskWarning { color: #C9834B; }
"""


class ConversationTaskSettingsDialog(QDialog):
    """Edit chat options, task debug/full-permission options in one place."""

    def __init__(
        self,
        settings: dict[str, Any],
        *,
        has_trace: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._values: dict[str, Any] | None = None
        self.view_trace_requested = False
        self.setWindowTitle("对话 / 任务配置")
        self.setModal(True)
        self.setMinimumWidth(620)
        self.setStyleSheet(CONVERSATION_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        title = QLabel("AMADEUS // CHAT & TASK CONFIG")
        title.setObjectName("alarmTitle")
        layout.addWidget(title)
        intro = QLabel(
            "普通聊天和电脑任务共用一个输入框，由主聊天模型自行决定是否调用桌面子代理。"
            "这里统一配置对话、任务权限和调试选项。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        existing_key = bool(str(settings.get("api_key", "")).strip())
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText(
            "已配置（留空则保持不变）" if existing_key else "请输入所选 LLM 的 API Key"
        )
        form.addRow("LLM API Key", self.api_key_edit)

        self.provider_combo = QComboBox()
        for label, provider in (
            ("DeepSeek 官方", llm_compat.PROVIDER_DEEPSEEK),
            ("OpenAI", llm_compat.PROVIDER_OPENAI),
            ("智谱 GLM", llm_compat.PROVIDER_GLM),
            ("Google Gemini", llm_compat.PROVIDER_GEMINI),
            ("其他 / 自定义 OpenAI 兼容", llm_compat.PROVIDER_OPENAI_COMPATIBLE),
        ):
            self.provider_combo.addItem(label, provider)
        current_provider = llm_compat.normalize_provider(settings.get("llm_provider"))
        provider_index = self.provider_combo.findData(current_provider)
        self.provider_combo.setCurrentIndex(provider_index if provider_index >= 0 else 0)
        self._last_provider = current_provider
        form.addRow("LLM 服务商", self.provider_combo)

        base_default, model_default = llm_compat.PROVIDER_DEFAULTS.get(
            current_provider,
            (llm_compat.DEFAULT_BASE_URL, llm_compat.DEFAULT_MODEL),
        )
        self.base_url_edit = QLineEdit(
            str(settings.get("llm_base_url") or base_default or llm_compat.DEFAULT_BASE_URL)
        )
        self.base_url_edit.setPlaceholderText("https://api.example.com/v1")
        form.addRow("API Base URL", self.base_url_edit)

        self.model_edit = QLineEdit(
            str(settings.get("llm_model") or model_default or llm_compat.DEFAULT_MODEL)
        )
        self.model_edit.setPlaceholderText("例如 deepseek-flash / gpt-4o-mini / qwen-plus")
        form.addRow("模型名", self.model_edit)
        self.provider_combo.currentIndexChanged.connect(self._provider_changed)

        self.thinking_combo = QComboBox()
        current_thinking = str(settings.get("thinking_level", "high"))
        for level, (label, _detail) in THINKING_LEVELS.items():
            self.thinking_combo.addItem(label, level)
        index = self.thinking_combo.findData(current_thinking)
        self.thinking_combo.setCurrentIndex(index if index >= 0 else 0)
        form.addRow("思考等级", self.thinking_combo)

        self.language_combo = QComboBox()
        current_language = str(settings.get("reply_language", "ja"))
        for language, label in REPLY_LANGUAGES.items():
            self.language_combo.addItem(label, language)
        index = self.language_combo.findData(current_language)
        self.language_combo.setCurrentIndex(index if index >= 0 else 0)
        form.addRow("输出语言", self.language_combo)
        layout.addLayout(form)

        provider_note = QLabel(
            "DeepSeek 官方协议会发送 thinking / reasoning_effort；OpenAI、智谱 GLM、"
            "Google Gemini 和其他兼容服务走标准 OpenAI Chat Completions 格式"
            "（使用各家官方 OpenAI 兼容 endpoint），可手动修改 Base URL 和模型名。"
            "结构化回复需要 JSON object 输出，"
            "电脑任务需要模型支持 tool calling，屏幕感知需要模型支持图片输入。"
            "思考等级对应的 thinking / reasoning_effort 只在 DeepSeek 官方协议下发送。"
        )
        provider_note.setObjectName("alarmMuted")
        provider_note.setWordWrap(True)
        layout.addWidget(provider_note)

        self.web_search_check = QCheckBox("启用联网搜索 / 公开网页读取")
        self.web_search_check.setChecked(
            settings.get("web_search_enabled", True) is True
        )
        layout.addWidget(self.web_search_check)

        debug_label = QLabel("任务调试")
        debug_label.setObjectName("alarmMuted")
        layout.addWidget(debug_label)
        self.reasoning_check = QCheckBox("显示模型思维过程（调试）")
        self.reasoning_check.setToolTip(
            "开启后，电脑任务开始时会自动打开任务过程窗口，并实时追加模型的完整内部思考。"
        )
        self.reasoning_check.setChecked(
            settings.get("agent_show_reasoning", False) is True
        )
        layout.addWidget(self.reasoning_check)
        self.trace_button = QPushButton("查看任务过程")
        self.trace_button.setEnabled(bool(has_trace))
        if has_trace:
            self.trace_button.setToolTip(
                "保存当前配置并关闭本窗口，然后打开最近一次电脑任务的过程窗口。"
            )
        else:
            self.trace_button.setToolTip("还没有电脑任务过程可以查看。")
        self.trace_button.clicked.connect(self._save_and_view_trace)
        layout.addWidget(self.trace_button)

        permission_label = QLabel("任务权限")
        permission_label.setObjectName("alarmMuted")
        layout.addWidget(permission_label)
        self.full_permission_check = QCheckBox("完全权限")
        self.full_permission_check.setChecked(
            settings.get("agent_full_permission", False) is True
        )
        self.full_permission_check.setToolTip(
            "开启后，电脑任务子代理执行 PowerShell、界面操作、浏览器填表/按键等操作时，"
            "不再调用风险判断，也不再弹出确认框；读取文件时也不再受敏感路径限制。"
        )
        layout.addWidget(self.full_permission_check)
        warning = QLabel(
            "完全权限开启后，子代理执行 PowerShell、界面点击、输入和浏览器操作时"
            "不再做风险判断、不再弹确认框；读取文本和列出目录 "
            "也会允许访问敏感路径、应用私有目录和系统目录。只建议在你明确信任的任务中开启，"
            "更改从下一次电脑任务生效。"
        )
        warning.setObjectName("taskWarning")
        warning.setWordWrap(True)
        layout.addWidget(warning)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(self.reject)
        save_button = QPushButton("保存")
        save_button.setDefault(True)
        save_button.clicked.connect(self._accept)
        buttons.addWidget(cancel_button)
        buttons.addWidget(save_button)
        layout.addLayout(buttons)

    def _accept(self) -> None:
        provider = llm_compat.normalize_provider(self.provider_combo.currentData())
        base_url = self.base_url_edit.text().strip()
        model = self.model_edit.text().strip()
        if not llm_compat.is_valid_base_url(base_url):
            QMessageBox.warning(
                self,
                "对话 / 任务配置",
                "API Base URL 必须以 http:// 或 https:// 开头，并包含主机名。",
            )
            self.base_url_edit.setFocus()
            return
        if not model:
            QMessageBox.warning(self, "对话 / 任务配置", "请填写模型名。")
            self.model_edit.setFocus()
            return
        self._values = {
            "api_key": self.api_key_edit.text().strip(),
            "llm_provider": provider,
            "llm_base_url": base_url,
            "llm_model": model,
            "thinking_level": str(self.thinking_combo.currentData() or "high"),
            "reply_language": str(self.language_combo.currentData() or "ja"),
            "web_search_enabled": self.web_search_check.isChecked(),
            "agent_show_reasoning": self.reasoning_check.isChecked(),
            "agent_full_permission": self.full_permission_check.isChecked(),
        }
        self.accept()

    def _provider_changed(self, _index: int) -> None:
        provider = self.provider_combo.currentData()
        previous = getattr(self, "_last_provider", provider)
        previous_base, previous_model = llm_compat.PROVIDER_DEFAULTS.get(
            previous, ("", "")
        )
        new_base, new_model = llm_compat.PROVIDER_DEFAULTS.get(provider, ("", ""))
        if new_base and self.base_url_edit.text().strip() in {"", previous_base}:
            self.base_url_edit.setText(new_base)
        if new_model and self.model_edit.text().strip() in {"", previous_model}:
            self.model_edit.setText(new_model)
        self._last_provider = provider

    def _save_and_view_trace(self) -> None:
        self._accept()
        self.view_trace_requested = True

    def values(self) -> dict[str, Any] | None:
        return dict(self._values) if self._values is not None else None
