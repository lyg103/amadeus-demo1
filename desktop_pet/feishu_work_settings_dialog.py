"""Settings panel for the pet's own Feishu connection and reminder limits."""
from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIntValidator
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from deepseek_client import (
    FEISHU_DOC_TTS_MODES,
    FEISHU_POLL_INTERVAL_DEFAULT,
    FEISHU_POLL_INTERVAL_MAX,
    FEISHU_POLL_INTERVAL_MIN,
    FEISHU_REMINDER_LEVELS,
    save_config,
)
from work_agent.feishu_setup import (
    auth_warning,
    complete_work_auth,
    get_work_connection_status,
    remove_work_profile,
    save_work_profile,
    start_work_auth,
)


class FeishuWorkSettingsDialog(QDialog):
    """App ID/Secret + independent sign-in + separate bubble/voice thresholds."""

    authFinished = Signal(bool, str)

    def __init__(
        self,
        settings: dict,
        parent: QWidget | None = None,
        log_fn: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self._log = log_fn or (lambda _message: None)
        self._status: dict = {}
        self._auth_running = False
        self._device_code = ""
        self._verification_url = ""

        self.setWindowTitle("飞书工作区设置")
        self.setModal(True)
        self.setMinimumWidth(680)
        self.setStyleSheet(
            """
            QDialog { background-color: #121110; color: #F7C686; }
            QLabel { color: #D6965C; }
            QLabel#feishuTitle { color: #E87A24; font-family: Consolas; font-size: 14px; font-weight: 700; letter-spacing: 1px; }
            QLabel#feishuStatus { color: #F7C686; }
            QLabel#feishuMuted { color: #9a8066; }
            QLabel#feishuLink { color: #F7C686; background: #0e0d0c; border: 1px solid #4a3520; padding: 5px; }
            QLineEdit, QComboBox { background-color: #0e0d0c; color: #F7C686; border: 1px solid #4a3520; border-radius: 3px; padding: 5px 7px; selection-background-color: #5a3215; selection-color: #FFF1DC; }
            QLineEdit:disabled, QComboBox:disabled { color: #7d6954; }
            QComboBox QAbstractItemView { background-color: #1a1613; color: #F7C686; selection-background-color: #5a3215; }
            QPushButton { background-color: #2a1c10; color: #F7C686; border: 1px solid #8a5422; padding: 6px 14px; border-radius: 3px; }
            QPushButton:hover { border-color: #E87A24; background-color: #382414; }
            QPushButton:disabled { color: #7d6954; border-color: #4a3520; }
            QFrame#feishuAuthBox { background-color: #191411; border: 1px solid #8a5422; border-radius: 3px; }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(9)

        title = QLabel("AMADEUS // FEISHU WORK CONSOLE")
        title.setObjectName("feishuTitle")
        layout.addWidget(title)
        intro = QLabel(
            "独立连接：程序自带 lark-cli，并用程序自己的本地配置与 user OAuth，"
            "不会读取或修改 DSH 的飞书登录。复用同一 App 时填写该应用的 App ID 和 App Secret 即可。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.status_label = QLabel("连接状态：正在读取…")
        self.status_label.setObjectName("feishuStatus")
        layout.addWidget(self.status_label)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self.app_id_edit = QLineEdit(str(self.settings.get("feishu_app_id", "")))
        self.app_id_edit.setPlaceholderText("App ID，例如 cli_...")
        self.app_secret_edit = QLineEdit()
        self.app_secret_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.app_secret_edit.setPlaceholderText("从飞书开发者后台的「凭证与基础信息」复制 App Secret")
        self.brand_combo = QComboBox()
        self.brand_combo.addItem("飞书（feishu）", "feishu")
        self.brand_combo.addItem("Lark（lark）", "lark")
        brand = str(self.settings.get("feishu_brand", "feishu"))
        brand_index = self.brand_combo.findData(brand)
        if brand_index >= 0:
            self.brand_combo.setCurrentIndex(brand_index)
        form.addRow("App ID", self.app_id_edit)
        form.addRow("App Secret", self.app_secret_edit)
        form.addRow("品牌", self.brand_combo)
        layout.addLayout(form)

        note = QLabel(
            "App Secret 只通过 stdin 交给 lark-cli 的本机 keychain，不写入 config.json，也不写入日志。"
            "独立登录使用程序自己的 lark-cli 配置目录；测试清空连接不会影响 DSH 的连接器。"
        )
        note.setObjectName("feishuMuted")
        note.setWordWrap(True)
        layout.addWidget(note)

        connection_buttons = QHBoxLayout()
        self.connect_button = QPushButton("保存并授权")
        self.connect_button.clicked.connect(self._connect_clicked)
        self.refresh_button = QPushButton("刷新状态")
        self.refresh_button.clicked.connect(self._refresh_status)
        self.clear_button = QPushButton("清除本程序连接")
        self.clear_button.clicked.connect(self._clear_clicked)
        connection_buttons.addWidget(self.connect_button)
        connection_buttons.addWidget(self.refresh_button)
        connection_buttons.addStretch(1)
        connection_buttons.addWidget(self.clear_button)
        layout.addLayout(connection_buttons)

        self.auth_box = QFrame(self)
        self.auth_box.setObjectName("feishuAuthBox")
        auth_layout = QVBoxLayout(self.auth_box)
        auth_layout.setContentsMargins(12, 9, 12, 9)
        self.auth_help = QLabel(
            "请在浏览器完成飞书授权；完成后本窗口会自动更新状态。若没有自动打开浏览器，"
            "可点击下方按钮或复制链接。"
        )
        self.auth_help.setWordWrap(True)
        auth_layout.addWidget(self.auth_help)
        self.auth_link = QLabel("")
        self.auth_link.setObjectName("feishuLink")
        self.auth_link.setWordWrap(True)
        self.auth_link.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        auth_layout.addWidget(self.auth_link)
        auth_actions = QHBoxLayout()
        self.open_browser_button = QPushButton("打开授权页面")
        self.open_browser_button.clicked.connect(self._open_auth_url)
        self.copy_link_button = QPushButton("复制链接")
        self.copy_link_button.clicked.connect(self._copy_auth_url)
        auth_actions.addWidget(self.open_browser_button)
        auth_actions.addWidget(self.copy_link_button)
        auth_actions.addStretch(1)
        auth_layout.addLayout(auth_actions)
        self.auth_box.setVisible(False)
        layout.addWidget(self.auth_box)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet("color: #4a3520; background: #4a3520; max-height: 1px;")
        layout.addWidget(divider)
        self.task_triage_check = QCheckBox(
            "启用任务整理（消息分类、摘要与 daily）"
        )
        self.task_triage_check.setChecked(
            self.settings.get("feishu_task_triage_enabled", True) is True
        )
        self.task_triage_check.setToolTip(
            "关闭后仍会轮询并采集飞书消息，但不再调用 LLM 做任务分类、摘要或写入 daily，也不生成新的工作提醒。"
        )
        layout.addWidget(self.task_triage_check)
        reminder_title = QLabel("飞书提醒（仅影响桌宠的气泡与语音，不影响采集、分类和 daily）")
        reminder_title.setObjectName("feishuTitle")
        layout.addWidget(reminder_title)

        reminder_form = QFormLayout()
        reminder_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        reminder_form.setHorizontalSpacing(12)
        reminder_form.setVerticalSpacing(8)
        self.bubble_combo = QComboBox()
        self.voice_combo = QComboBox()
        for key, (label, _rank) in FEISHU_REMINDER_LEVELS.items():
            self.bubble_combo.addItem(label, key)
            self.voice_combo.addItem(label, key)
        self._select_level(self.bubble_combo, str(self.settings.get("feishu_bubble_level", "medium")), "medium")
        self._select_level(self.voice_combo, str(self.settings.get("feishu_voice_level", "high")), "high")
        self.doc_tts_combo = QComboBox()
        for key, label in FEISHU_DOC_TTS_MODES.items():
            self.doc_tts_combo.addItem(label, key)
        doc_tts_index = self.doc_tts_combo.findData(
            str(self.settings.get("feishu_doc_tts_mode", "title"))
        )
        self.doc_tts_combo.setCurrentIndex(doc_tts_index if doc_tts_index >= 0 else 0)
        self.poll_edit = QLineEdit(
            str(
                int(
                    self.settings.get(
                        "feishu_poll_interval_seconds", FEISHU_POLL_INTERVAL_DEFAULT
                    )
                )
            )
        )
        self.poll_edit.setValidator(
            QIntValidator(FEISHU_POLL_INTERVAL_MIN, FEISHU_POLL_INTERVAL_MAX, self)
        )
        self.poll_edit.setPlaceholderText(str(FEISHU_POLL_INTERVAL_DEFAULT))
        self.poll_edit.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.poll_edit.setFixedWidth(110)
        self.poll_edit.setToolTip(
            "飞书 @我 / 私聊消息的探测周期。每次探测约 0.9 秒；"
            "请输入 10–3600 的整数，单位秒，默认 30 秒。"
        )
        reminder_form.addRow("气泡提醒等级", self.bubble_combo)
        reminder_form.addRow("语音播报等级", self.voice_combo)
        reminder_form.addRow("文档语音播报", self.doc_tts_combo)
        reminder_form.addRow("刷新周期（秒）", self.poll_edit)
        layout.addLayout(reminder_form)
        reminder_note = QLabel(
            "语音门槛只在消息同时也通过气泡门槛时生效：例如气泡=中、高，语音=全部，则 low 仍不打扰。"
            "气泡=关闭时不弹气泡也不播报。刷新周期直接输入整数，单位秒，范围 10–3600，默认 30。"
            "文档语音播报单独控制文档摘要：默认只读标题，也可关闭或朗读完整摘要；"
            "文档是否弹气泡仍由气泡提醒等级决定。关闭「启用任务整理」后，"
            "仍保留采集和手动查看未完成任务，但不调用 LLM 做分类、摘要或 daily。"
        )
        reminder_note.setObjectName("feishuMuted")
        reminder_note.setWordWrap(True)
        layout.addWidget(reminder_note)

        footer = QHBoxLayout()
        self.footer_status = QLabel("")
        self.footer_status.setObjectName("feishuMuted")
        self.save_button = QPushButton("保存提醒等级并关闭")
        self.save_button.clicked.connect(self._save_and_close)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.reject)
        footer.addWidget(self.footer_status, 1)
        footer.addWidget(self.save_button)
        footer.addWidget(close_button)
        layout.addLayout(footer)

        self.authFinished.connect(self._on_auth_finished)
        self._refresh_status()

    def _select_level(self, combo: QComboBox, level: str, default: str) -> None:
        index = combo.findData(level)
        if index < 0:
            index = combo.findData(default)
        combo.setCurrentIndex(max(0, index))

    def _update_controls(self) -> None:
        busy = self._auth_running
        self.connect_button.setEnabled(not busy)
        self.connect_button.setText("等待浏览器授权…" if busy else "保存并授权")
        self.save_button.setEnabled(not busy)
        self.refresh_button.setEnabled(not busy)
        self.clear_button.setEnabled(not busy and bool(self._status.get("configured")))
        for widget in (self.app_id_edit, self.app_secret_edit, self.brand_combo):
            widget.setEnabled(not busy)
        for widget in (self.bubble_combo, self.voice_combo):
            widget.setEnabled(not busy)
        self.task_triage_check.setEnabled(not busy)
        self.doc_tts_combo.setEnabled(not busy)
        self.poll_edit.setEnabled(not busy)

    def _refresh_status(self) -> None:
        if self._auth_running:
            return
        try:
            status = get_work_connection_status()
        except Exception as exc:
            self._status = {}
            self.status_label.setText(f"连接状态：读取失败 — {str(exc)[:220]}")
            self._update_controls()
            return
        self._status = status
        if not status.get("configured"):
            self.status_label.setText("连接状态：未配置独立连接（等待填写 App ID / App Secret）")
        elif status.get("authorized"):
            user = status.get("user_name") or "用户"
            self.status_label.setText(
                f"连接状态：已授权 · {user} · app {status.get('app_id', '')} · token {status.get('token_status', '')}"
            )
        else:
            self.status_label.setText(
                "连接状态：应用已保存，尚未完成用户授权（点击「保存并授权」）"
            )
        if status.get("configured"):
            if not self.app_id_edit.text().strip():
                self.app_id_edit.setText(str(status.get("app_id") or ""))
            brand_index = self.brand_combo.findData(status.get("brand") or "feishu")
            if brand_index >= 0:
                self.brand_combo.setCurrentIndex(brand_index)
            self.app_secret_edit.setPlaceholderText("已保存在 lark-cli keychain；留空保持不变")
        else:
            self.app_secret_edit.setPlaceholderText(
                "从飞书开发者后台的「凭证与基础信息」复制 App Secret"
            )
        self._update_controls()

    def _poll_interval_value(self) -> int | None:
        raw = self.poll_edit.text().strip()
        if not raw.isdigit():
            return None
        value = int(raw)
        if value < FEISHU_POLL_INTERVAL_MIN or value > FEISHU_POLL_INTERVAL_MAX:
            return None
        return value

    def _show_poll_interval_error(self) -> None:
        QMessageBox.warning(
            self,
            "飞书工作区设置",
            f"刷新周期请输入 {FEISHU_POLL_INTERVAL_MIN}–{FEISHU_POLL_INTERVAL_MAX} 的整数（秒）。",
        )
        self.poll_edit.setFocus()
        self.poll_edit.selectAll()

    def _apply_settings(self) -> bool:
        interval = self._poll_interval_value()
        if interval is None:
            return False
        self.settings["feishu_app_id"] = self.app_id_edit.text().strip()
        self.settings["feishu_brand"] = str(self.brand_combo.currentData() or "feishu")
        self.settings["feishu_bubble_level"] = str(self.bubble_combo.currentData() or "medium")
        self.settings["feishu_voice_level"] = str(self.voice_combo.currentData() or "high")
        self.settings["feishu_doc_tts_mode"] = str(
            self.doc_tts_combo.currentData() or "title"
        )
        self.settings["feishu_task_triage_enabled"] = self.task_triage_check.isChecked()
        self.settings["feishu_poll_interval_seconds"] = interval
        save_config(self.settings)
        return True

    def _save_and_close(self) -> None:
        if self._auth_running:
            return
        if not self._apply_settings():
            self._show_poll_interval_error()
            return
        self._log(
            "config updated: feishu_bubble_level="
            f"{self.settings.get('feishu_bubble_level')} feishu_voice_level="
            f"{self.settings.get('feishu_voice_level')} feishu_doc_tts_mode="
            f"{self.settings.get('feishu_doc_tts_mode')} feishu_poll_interval_seconds="
            f"{self.settings.get('feishu_poll_interval_seconds')} "
            f"feishu_task_triage_enabled={self.settings.get('feishu_task_triage_enabled')}"
        )
        self.accept()

    def _connect_clicked(self) -> None:
        if self._auth_running:
            return
        app_id = self.app_id_edit.text().strip()
        secret = self.app_secret_edit.text().strip()
        brand = str(self.brand_combo.currentData() or "feishu")
        if not app_id:
            QMessageBox.warning(self, "飞书工作区设置", "请填写 App ID。")
            self.app_id_edit.setFocus()
            return
        if self._poll_interval_value() is None:
            self._show_poll_interval_error()
            return
        status = self._status
        configured = bool(status.get("configured"))
        if not secret:
            if not configured:
                QMessageBox.warning(self, "飞书工作区设置", "首次连接需要填写 App Secret。")
                self.app_secret_edit.setFocus()
                return
            if status.get("app_id") != app_id or status.get("brand") != brand:
                QMessageBox.warning(
                    self,
                    "飞书工作区设置",
                    "App ID 或品牌发生了变化；请重新填写 App Secret 后再保存。",
                )
                self.app_secret_edit.setFocus()
                return
        elif configured:
            answer = QMessageBox.question(
                self,
                "更新独立飞书连接",
                "将重建本程序自己的飞书 profile 并清除其旧登录 token；"
                "DSH 的连接器不会被修改。继续？",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if secret:
            try:
                save_work_profile(app_id, secret, brand)
            except Exception as exc:
                QMessageBox.warning(self, "飞书工作区设置", f"保存 App 连接失败：{str(exc)[:600]}")
                return
            self.app_secret_edit.clear()
            self._log(f"feishu work profile updated app_id={app_id} brand={brand}")
        if not self._apply_settings():
            self._show_poll_interval_error()
            return
        self._refresh_status()
        if not self._status.get("configured"):
            QMessageBox.warning(
                self, "飞书工作区设置", "lark-cli 没有显示已保存的独立 profile，请刷新状态后重试。"
            )
            return
        try:
            auth = start_work_auth()
        except Exception as exc:
            self._log("feishu work auth start failed")
            QMessageBox.warning(self, "飞书授权", f"无法发起飞书授权：{str(exc)[:600]}")
            return
        self._device_code = str(auth["device_code"])
        self._verification_url = str(auth["verification_url"])
        self.auth_link.setText(self._verification_url)
        self.auth_box.setVisible(True)
        self.footer_status.setText("")
        self._auth_running = True
        self._update_controls()
        self._log("feishu work auth started; waiting for browser authorization")
        QDesktopServices.openUrl(QUrl(self._verification_url))
        threading.Thread(
            target=self._complete_auth_worker,
            args=(self._device_code,),
            name="amadeus-feishu-auth",
            daemon=True,
        ).start()

    def _complete_auth_worker(self, device_code: str) -> None:
        try:
            result = complete_work_auth(device_code)
            warning = auth_warning(result)
            message = "飞书用户授权完成。" + (f"\n\n{warning}" if warning else "")
            ok = True
        except Exception as exc:
            ok = False
            message = str(exc)[:700] or type(exc).__name__
        try:
            self.authFinished.emit(ok, message)
        except RuntimeError:
            # The dialog was closed while device-flow polling was in flight.
            pass

    def _on_auth_finished(self, ok: bool, message: str) -> None:
        self._auth_running = False
        self._device_code = ""
        self._verification_url = ""
        self.auth_box.setVisible(False)
        self._refresh_status()
        if ok:
            self._log("feishu work auth succeeded")
            self.footer_status.setText("飞书授权完成。")
            QMessageBox.information(self, "飞书授权", message)
        else:
            self._log("feishu work auth failed")
            QMessageBox.warning(self, "飞书授权失败", message)
        self._update_controls()

    def _open_auth_url(self) -> None:
        if self._verification_url:
            QDesktopServices.openUrl(QUrl(self._verification_url))

    def _copy_auth_url(self) -> None:
        if self._verification_url:
            QApplication.clipboard().setText(self._verification_url)
            self.footer_status.setText("授权链接已复制。")

    def _clear_clicked(self) -> None:
        if self._auth_running:
            return
        answer = QMessageBox.question(
            self,
            "清除本程序连接",
            "确定清除本程序自己的飞书应用配置与登录 token？这会移除独立的 lark-cli profile；"
            "不会影响 DSH 的飞书连接器。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            removed = remove_work_profile()
        except Exception as exc:
            QMessageBox.warning(self, "清除连接失败", str(exc)[:600])
            return
        self.settings["feishu_app_id"] = ""
        self.settings["feishu_brand"] = "feishu"
        save_config(self.settings)
        self.app_id_edit.clear()
        self.app_secret_edit.clear()
        brand_index = self.brand_combo.findData("feishu")
        if brand_index >= 0:
            self.brand_combo.setCurrentIndex(brand_index)
        self._refresh_status()
        self._log(f"feishu work connection cleared removed={removed}")
        self.footer_status.setText("已清除本程序的飞书连接。")
