"""Native dialogs for exchanging local records and installing a verified update."""
import hashlib
import os
import subprocess

from PySide6.QtCore import QThreadPool, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QFormLayout, QLineEdit, QProgressBar, QVBoxLayout

from assistant import protect
from cloud_sync import (ADDITIONAL_MODES, DEFAULT_REPO_PATH, PAGES_URL, apply_remote_payload,
                        build_sync_payload, cloud_profile, diff_sync_preview, pull_remote, push_remote, sync_digest, sync_preview_text,
                        validate_cloud_config, verify_remote)
from lan import Pairing, Share, addresses, current_snapshot, exchange, merge_snapshot
from sync_help import NEW_REPO_URL, SyncHelp, TOKENS_MANAGE_URL, WEB_SYNC_URL, open_token_page, open_url
from ui import ChoiceBox, Job, box, button, choose, label, toolbar
from updater import RELEASES, VERSION, check_update, fetch_installer


class BackgroundDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.job = None

    def run_job(self, work, complete, progress=None):
        if self.job:
            return
        self.status.setText("正在处理…")
        self.set_busy(True)
        job = self.job = Job(work)

        def done(result):
            self.job = None
            self.set_busy(False)
            if not job.stop.is_set():
                complete(result)

        def failed(message):
            self.job = None
            self.set_busy(False)
            self.status.setText(message)

        job.signals.succeeded.connect(done, Qt.ConnectionType.QueuedConnection)
        job.signals.failed.connect(failed, Qt.ConnectionType.QueuedConnection)
        if progress:
            job.signals.progress.connect(progress, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def reject(self):
        if self.job:
            self.job.stop.set()
        super().reject()


class LanDialog(BackgroundDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("局域网同步")
        self.resize(740, 560)
        self.share = None
        self.incoming = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(12)
        layout.addWidget(label("局域网同步", "Title"))
        layout.addWidget(label("两台电脑连接同一网络。可交换练习记录、错题、收藏、标记、词卡与拼写进度。涉及 ESQ 记录时，请先在两台电脑导入相同题库。", "Muted"))
        guide_box, guide_body = box("AudioShelf", 12, 4)
        guide_body.addLayout(toolbar(label("使用步骤", "RowTitle"), None,
                                     button("局域网同步帮助", lambda: SyncHelp(self, "lan", window=self.window).exec(), "Quiet")))
        guide_body.addWidget(label(
            "1. 两台电脑连接同一 Wi-Fi / 路由器  →  2. 电脑 A 点「开启配对」并「复制配对码」\n"
            "3. 电脑 B 粘贴配对码并点「交换记录」  →  4. 两边各自点「合并收到的记录」完成",
            "Muted",
        ))
        layout.addWidget(guide_box)
        host_panel, host = box()
        host.addWidget(label("生成配对码", "Heading"))
        self.interface = ChoiceBox()
        self.interface.setAccessibleName("用于配对的本机地址")
        self.interface.addItems(addresses())
        self.start = button("开启配对", self.host, "Primary")
        self.stop = button("停止配对", self.stop_share)
        self.copy = button("复制配对码", self.copy_code)
        host.addLayout(toolbar(label("本机地址"), self.interface, self.start, self.copy, self.stop, None))
        self.code = QLineEdit(readOnly=True)
        self.code.setPlaceholderText("开启后显示配对码，转给另一台电脑")
        host.addWidget(self.code)
        layout.addWidget(host_panel)
        join_panel, join = box()
        join.addWidget(label("使用配对码", "Heading"))
        self.target = QLineEdit()
        self.target.setPlaceholderText("粘贴另一台电脑的配对码")
        self.connect_peer = button("交换记录", self.join, "Primary")
        join.addLayout(toolbar(self.target, self.connect_peer))
        self.apply = button("合并收到的记录", self.apply_records, "Primary")
        join.addLayout(toolbar(self.apply, None))
        layout.addWidget(join_panel)
        self.status = label("配对码单次有效，五分钟后过期。收到记录后可确认合并。", "Muted")
        layout.addWidget(self.status)
        layout.addStretch(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.set_busy(False)

    def set_busy(self, busy):
        self.start.setEnabled(not busy and self.share is None and self.incoming is None and self.interface.count() > 0)
        self.connect_peer.setEnabled(not busy and self.share is None and self.incoming is None)
        self.stop.setEnabled(self.share is not None)
        self.copy.setEnabled(self.share is not None)
        self.apply.setEnabled(not busy and self.incoming is not None)

    def host(self):
        try:
            self.share = Share(self.interface.currentText(), current_snapshot(self.window))
        except (OSError, ValueError, RuntimeError) as error:
            self.status.setText(str(error))
            return
        self.code.setText(self.share.pairing.code())
        self.timer.start(250)
        self.status.setText("正在等待另一台电脑。持有码且通过验证的设备可以交换学习记录。")
        self.set_busy(False)

    def copy_code(self):
        if self.share:
            QApplication.clipboard().setText(self.code.text())
            self.status.setText("已复制配对码。")

    def stop_share(self, message="已停止配对。"):
        if self.share:
            self.share.close()
            self.share = None
        self.timer.stop()
        self.code.clear()
        self.status.setText(message)
        self.set_busy(False)

    def poll(self):
        if self.share is None:
            return
        incoming = self.share.received()
        if incoming is not None:
            self.stop_share()
            self.received(incoming)
        elif self.share.expired():
            self.stop_share("配对码已过期，可以重新开启。")

    def join(self):
        try:
            pairing = Pairing.read(self.target.text())
            snapshot = current_snapshot(self.window)
        except (ValueError, RuntimeError) as error:
            self.status.setText(str(error))
            return
        self.run_job(lambda progress, stop: exchange(pairing, snapshot), self.received)

    def received(self, snapshot):
        self.incoming = snapshot
        self.target.clear()
        sessions = (snapshot.get("study") or {}).get("sessions", [])
        count = len(sessions) if isinstance(sessions, list) else 0
        self.status.setText(f"已收到 {count} 次练习记录和 {len(snapshot['vocabulary'])} 个词条。点击「合并收到的记录」应用。")
        self.set_busy(False)

    def apply_records(self):
        try:
            sessions, words = merge_snapshot(self.window, self.incoming)
        except (ValueError, OSError, RuntimeError) as error:
            self.status.setText(str(error))
            return
        self.incoming = None
        self.status.setText(f"同步合并完成。新增或更新 {sessions} 次练习、{words} 个词条。")
        self.set_busy(False)

    def reject(self):
        self.stop_share()
        super().reject()


class UpdateDialog(BackgroundDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("软件更新")
        self.resize(610, 315)
        self.update = None
        self.path = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(12)
        layout.addWidget(label("软件更新", "Title"))
        layout.addWidget(label(f"当前版本 {VERSION}", "Muted"))
        layout.addWidget(label("从本项目的 GitHub Releases 检查正式版。下载安装包后，会校验大小和 SHA-256。", "Muted"))
        self.status = label("可检查是否有新版本。", "Muted")
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        self.check = button("检查更新", self.lookup, "Primary")
        self.download = button("下载更新", self.fetch)
        self.install = button("打开安装程序", self.install_update)
        layout.addLayout(toolbar(self.check, self.download, self.install, None))
        layout.addLayout(toolbar(button("打开 Releases", lambda: QDesktopServices.openUrl(QUrl(RELEASES))), None))
        layout.addStretch(1)
        self.set_busy(False)

    def set_busy(self, busy):
        self.check.setEnabled(not busy)
        self.download.setEnabled(not busy and self.update is not None)
        self.install.setEnabled(not busy and self.path is not None)
        if not busy:
            self.progress.hide()

    def lookup(self):
        self.update = self.path = None
        self.run_job(lambda progress, stop: check_update(stop), self.checked)

    def checked(self, update):
        self.update = update
        self.status.setText(f"新版 {update.version} · {update.size / 1048576:.1f} MiB" if update else "当前已是最新正式版。")
        self.set_busy(False)

    def fetch(self):
        self.path = None
        candidate = self.update
        self.progress.setValue(0)
        self.progress.show()
        self.run_job(lambda progress, stop: fetch_installer(candidate, self.window.content.profile / "updates", progress, stop),
                     self.downloaded, self.progress.setValue)

    def downloaded(self, path):
        self.path = path
        self.status.setText("安装包已下载并通过校验。可打开安装程序进行覆盖安装。")
        self.set_busy(False)

    def install_update(self):
        if os.name != "nt" or not choose(self, "将打开安装程序并退出「素笺研习」。现在安装更新？", "软件更新"):
            return
        try:
            with self.path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if self.path.stat().st_size != self.update.size or digest != self.update.digest:
                raise RuntimeError("安装包内容已改变，请重新下载。")
            subprocess.Popen([str(self.path)])
        except (OSError, RuntimeError) as error:
            self.status.setText(str(error))
            return
        self.accept()
        self.window.close()


class CloudSyncDialog(BackgroundDialog):
    """Choose and synchronize a local cloud storage profile."""

    def __init__(self, window, *, quick=False):
        super().__init__(window)
        self.setWindowTitle("云端同步 · 网页互通")
        self.resize(740, 670)
        saved = cloud_profile(window.prefs)
        self.mode = saved["mode"]
        self.drafts = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(11)
        layout.addWidget(label("云端同步（桌面端 ↔ 网页版互通）", "Title"))
        layout.addWidget(label("选择存储通道，在桌面端与网页端双向合并学习记录和生词本。", "Muted"))

        guide_box, guide_body = box("AudioShelf", 13, 5)
        self.create_token_btn = button("创建 Gist Token ↗", lambda: open_token_page(self.mode_choice.currentData() or "gist"), "Quiet")
        self.new_repo_btn = button("新建私有仓库 ↗", lambda: open_url(NEW_REPO_URL), "Quiet")
        guide_body.addLayout(toolbar(
            label("首次使用教程（3 步开通）", "RowTitle"),
            None,
            self.new_repo_btn,
            self.create_token_btn,
            button("完整互传教程", lambda: SyncHelp(self, "cloud", window=self.window).exec(), "Quiet"),
        ))
        self.guide_hint = label("", "Muted")
        guide_body.addWidget(self.guide_hint)
        layout.addWidget(guide_box)

        card, card_body = box("Card", 16, 10)
        form = QFormLayout()
        form.setSpacing(10)
        self.mode_choice = ChoiceBox()
        self.mode_choice.addItem("GitHub 私密 Gist（零配置，推荐）", "gist")
        self.mode_choice.addItem("GitHub 私有仓库（owner/repo）", "repo")
        self.mode_choice.addItem("WebDAV", "webdav")
        self.mode_choice.addItem("Gitee 私有仓库（owner/repo）", "gitee_repo")
        self.mode_choice.addItem("自定义 HTTP", "custom_http")
        idx = self.mode_choice.findData(saved.get("mode", "gist"))
        self.mode_choice.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow(label("存储后端"), self.mode_choice)

        self.inputs = {}
        self.field_names = {}
        for key, title in (("token", "GitHub Token"), ("passphrase", "同步口令（可选）"), ("gist_id", "Gist ID"), ("repo", "私有仓库"),
                           ("branch", "分支"), ("url", "同步 URL"), ("username", "用户名"), ("path", "同步文件")):
            field = QLineEdit()
            caption = label(title)
            caption.setBuddy(field)
            self.inputs[key] = field
            self.field_names[key] = caption
            form.addRow(caption, field)
        self.token_input, self.gist_input, self.repo_input, self.branch_input = (
            self.inputs[key] for key in ("token", "gist_id", "repo", "branch")
        )
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.inputs["passphrase"].setEchoMode(QLineEdit.EchoMode.Password)
        self.repo_input.setPlaceholderText("owner/repo")
        self.inputs["url"].setPlaceholderText("https://")
        self.inputs["path"].setPlaceholderText(DEFAULT_REPO_PATH)
        self.gist_input.setPlaceholderText("首次同步可留空")
        card_body.addLayout(form)
        layout.addWidget(card)

        self.account_label = label(
            "凭据使用 Windows DPAPI 保存至本机。",
            "Muted",
        )
        layout.addWidget(self.account_label)
        self.auto_sync = QCheckBox("自动静默同步（仅此设备）")
        self.auto_sync.setChecked(bool(window.prefs.get("auto_sync")))
        self.auto_sync.toggled.connect(self.save_auto_sync)
        layout.addWidget(self.auto_sync)
        self.status = label("就绪。", "Muted")
        layout.addWidget(self.status)

        self.verify_btn = button("验证并保存", self.verify_and_save)
        self.sync_btn = button("双向同步（推荐）", self.two_way_sync, "Primary")
        self.preview_btn = button("预览合并差异", self.preview_sync)
        self.pull_btn = button("仅拉取并合并", self.pull_only)
        self.push_btn = button("仅上传本机", self.push_only)
        self.web_btn = button("打开网页版「云端互通」↗", lambda: open_url(WEB_SYNC_URL))
        layout.addLayout(toolbar(self.verify_btn, self.sync_btn, self.preview_btn, self.pull_btn, self.push_btn, None))
        layout.addLayout(toolbar(self.web_btn, None))
        layout.addStretch(1)

        self._load_mode(saved)
        self.mode_choice.currentIndexChanged.connect(self._toggle_mode_fields)
        self.mode_choice.setFocus()
        if quick:
            QTimer.singleShot(0, self.two_way_sync)

    def _load_mode(self, saved):
        for name, field in self.inputs.items():
            value = saved.get(name, "")
            field.setProperty("credential_error", False)
            if name in ("token", "passphrase") and name not in saved:
                try:
                    value = protect(saved.get(name + "_enc", ""), decrypt=True)
                except (OSError, ValueError) as error:
                    field.setProperty("credential_error", True)
                    self.status.setText(str(error))
                else:
                    field.setProperty("credential_error", False)
            field.setText(value)
        specific = {
            "gist": ("gist_id",), "repo": ("repo", "branch"),
            "gitee_repo": ("repo", "branch", "path"), "webdav": ("url", "username", "path"),
            "custom_http": ("url",),
        }
        for name, field in self.inputs.items():
            visible = name in ("token", "passphrase") or name in specific[self.mode]
            field.setVisible(visible)
            self.field_names[name].setVisible(visible)
        self.field_names["token"].setText({
            "webdav": "应用密码", "gitee_repo": "Gitee 私人令牌", "custom_http": "Bearer Token（可选）",
        }.get(self.mode, "GitHub Token"))
        self.branch_input.setPlaceholderText("master" if self.mode == "gitee_repo" else "main")
        github = self.mode not in ADDITIONAL_MODES
        self.create_token_btn.setVisible(github)
        self.create_token_btn.setText("创建仓库 Token ↗" if self.mode == "repo" else "创建 Gist Token ↗")
        self.new_repo_btn.setVisible(self.mode == "repo")
        self.guide_hint.setText({
            "gist": "创建带 gist 权限的令牌。首次双向同步会自动创建或定位私密 Gist。",
            "repo": "先建立私有仓库，使用带 repo 权限的令牌和对应分支。",
            "webdav": "填写目录或 JSON 文件地址、用户名和应用密码。网页端连接同一服务时需要开放 CORS。",
            "gitee_repo": "先在 Gitee 建立私有仓库并初始化分支，使用具备读写权限的私人令牌。",
            "custom_http": "填写能接收 GET / PUT JSON 的 HTTPS 端点。若服务器设置了认证，请填写 Bearer Token。",
        }[self.mode])
        self.account_label.setText(f"已验证账号 @{saved['user']}" if saved.get("user") else "凭据使用 Windows DPAPI 保存至本机。")

    def _toggle_mode_fields(self):
        draft = {**self._config(), "token": self.token_input.text()}
        phrase = self.inputs["passphrase"]
        if phrase.property("credential_error") and not phrase.text():
            draft.pop("passphrase")
            stored = self.window.prefs.get("cloud_sync") or {}
            draft["passphrase_enc"] = stored.get("passphrases", {}).get(self.mode, "")
        self.drafts[self.mode] = draft
        self.mode = self.mode_choice.currentData()
        stored = self.window.prefs.get("cloud_sync") or {}
        saved = cloud_profile({**self.window.prefs, "cloud_sync": {**stored, "mode": self.mode}})
        self._load_mode(self.drafts.get(self.mode, saved))

    def _config(self):
        values = {key: field.text().strip() for key, field in self.inputs.items() if key not in ("token", "passphrase")}
        values["passphrase"] = self.inputs["passphrase"].text()
        stored = self.window.prefs.get("cloud_sync") or {}
        profile = stored.get("profiles", {}).get(self.mode, {}) if self.mode in ADDITIONAL_MODES else stored
        values.update(mode=self.mode, user=profile.get("user", ""), path=values["path"] or DEFAULT_REPO_PATH)
        values["branch"] = values["branch"] or ("master" if self.mode == "gitee_repo" else "main")
        return values

    def _persist(self, cfg, token, *, user=None, gist_id=None, save_passphrase=True):
        stored = dict(self.window.prefs.get("cloud_sync") or {})
        mode = cfg["mode"]
        old = stored.get("profiles", {}).get(mode, {}) if mode in ADDITIONAL_MODES else stored
        config = {key: value for key, value in cfg.items() if key not in ("passphrase", "passphrase_enc")}
        config["token_enc"] = old.get("token_enc", "")
        passphrase = cfg.get("passphrase", "")
        protected = protect(passphrase) if passphrase else ""
        if save_passphrase:
            stored["passphrases"] = {**stored.get("passphrases", {}), mode: protected}
        if token or config["token_enc"]:
            config["token_enc"] = protect(token)
        if user is not None:
            config["user"] = user
        if gist_id is not None:
            config["gist_id"] = gist_id
            self.gist_input.setText(gist_id)
        if mode in ADDITIONAL_MODES:
            stored["profiles"] = {**stored.get("profiles", {}), mode: config}
            stored["mode"] = mode
        else:
            stored.update(config)
        self.window.prefs["cloud_sync"] = stored
        self.window.save_prefs()
        self.window.refresh_cloud_badge()
        return {**config, "passphrase": passphrase}

    def _prepare_connection(self, *, persist=True):
        phrase = self.inputs["passphrase"]
        if phrase.property("credential_error") and not phrase.text():
            raise ValueError("无法读取本机保存的同步口令，请重新填写。")
        token = self.token_input.text().strip()
        if not token and self.mode != "custom_http":
            raise ValueError("请填写此通道的应用密码或令牌。")
        cfg = self._config()
        validate_cloud_config(cfg, token)
        return (self._persist(cfg, token, save_passphrase=False) if persist else cfg), token

    def set_busy(self, busy):
        for btn in (self.verify_btn, self.sync_btn, self.pull_btn, self.push_btn, self.preview_btn, self.mode_choice, *self.inputs.values()):
            btn.setEnabled(not busy)

    def verify_and_save(self):
        try:
            cfg, token = self._prepare_connection()
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            return
        self.run_job(lambda progress, stop: verify_remote(cfg, token), lambda info: self._verified(cfg, token, info))

    def _verified(self, cfg, token, info):
        login = info.get("login") or ""
        self._persist(cfg, token, user=login)
        self.account_label.setText(f"已验证账号 @{login}" if login else "设置已保存至本机。")
        self.status.setText("连接验证成功。")

    def pull_only(self):
        try:
            cfg, token = self._prepare_connection()
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            return
        self.run_job(lambda progress, stop: pull_remote(cfg, token), lambda res: self._pulled(cfg, token, res))

    def _pulled(self, cfg, token, remote):
        try:
            payload = remote.get("payload")
            stats = apply_remote_payload(self.window, payload) if payload else None
            self._persist(cfg, token, gist_id=remote.get("gist_id"))
            if stats is None:
                self.status.setText("云端尚无同步文件，可点击「双向同步」或「仅上传本机」初始化云端数据。")
                return
        except Exception as error:
            self.status.setText(f"无法合并云端学习记录。{error}")
            return
        pending = " 请在准备题库后再次同步真题记录。" if stats["study_pending"] else ""
        self.status.setText(
            f"已合并 {stats['sessions']} 次练习、{stats['vocab_changed']} 条词卡变更与拼写进度。{pending}"
        )

    def push_only(self):
        try:
            cfg, token = self._prepare_connection()
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            return
        try:
            payload = build_sync_payload(self.window, user_login=cfg.get("user", ""))
        except Exception as error:
            self.status.setText(f"无法准备上传的学习记录。{error}")
            return
        self.run_job(lambda progress, stop: push_remote(cfg, token, payload), lambda res: self._pushed(cfg, token, res))

    def _pushed(self, cfg, token, result):
        self._persist(cfg, token, gist_id=result.get("gist_id"))
        target = self.mode_choice.currentText()
        self.status.setText(f"已将本机最新记录上传至{target}。")

    def reject(self):
        if self.job:
            self.status.setText("正在处理同步请求，请稍候。")
            return
        super().reject()

    def save_auto_sync(self, enabled):
        self.window.prefs["auto_sync"] = enabled
        self.window.save_prefs()
        if enabled:
            self.window.auto_sync_requested = True

    def preview_sync(self):
        try:
            cfg, token = self._prepare_connection(persist=False)
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            return
        self.run_job(lambda progress, stop: pull_remote(cfg, token),
                     lambda result: self._confirm_preview(cfg, token, result))

    def _confirm_preview(self, cfg, token, remote):
        try:
            local = build_sync_payload(self.window)
            baseline = sync_digest(local)
            summary = sync_preview_text(diff_sync_preview(local, remote.get("payload")))
            dialog = QDialog(self)
            dialog.setWindowTitle("预览合并差异")
            layout = QVBoxLayout(dialog)
            layout.addWidget(label(summary))
            confirm = button("确认双向同步", dialog.accept, "Primary")
            layout.addLayout(toolbar(confirm, button("取消", dialog.reject), None))
            confirm.setFocus()
            try:
                accepted = dialog.exec()
            finally:
                dialog.deleteLater()
            if not accepted:
                return
            if baseline != sync_digest(build_sync_payload(self.window)):
                self.status.setText("本地记录已变化，请重新预览。")
                return
        except (ValueError, OSError, RuntimeError) as error:
            self.status.setText(str(error))
            return
        def checked(current):
            try:
                if current != remote or baseline != sync_digest(build_sync_payload(self.window)):
                    self.status.setText("同步记录已变化，请重新预览。")
                    return
                stored = self._persist(cfg, token, save_passphrase=False)
            except (ValueError, OSError, RuntimeError) as error:
                self.status.setText(str(error))
                return
            self._finish_two_way(stored, token, current)
        self.run_job(lambda progress, stop: pull_remote(cfg, token), checked)

    def two_way_sync(self):
        try:
            cfg, token = self._prepare_connection()
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            return
        self.run_job(lambda progress, stop: pull_remote(cfg, token), lambda res: self._finish_two_way(cfg, token, res))

    def _finish_two_way(self, cfg, token, remote):
        try:
            if remote.get("gist_id"):
                cfg = {**cfg, "gist_id": remote["gist_id"]}
            remote_payload = remote.get("payload")
            stats = apply_remote_payload(self.window, remote_payload)
            merged_payload = build_sync_payload(self.window, user_login=cfg.get("user", ""), existing_remote=remote_payload)
            digest = sync_digest(build_sync_payload(self.window))
        except Exception as error:
            self.status.setText(f"双向同步未完成。{error}")
            return
        self.run_job(
            lambda progress, stop: push_remote(cfg, token, merged_payload, sha=remote.get("sha"), remote=remote),
            lambda res: self._two_way_done(cfg, token, stats, res, digest),
        )

    def _two_way_done(self, cfg, token, stats, result, digest):
        cfg = self._persist(cfg, token, gist_id=result.get("gist_id") or cfg.get("gist_id") or None)
        self.window.mark_cloud_synced(cfg, digest)
        target = self.mode_choice.currentText()
        if stats.get("merged"):
            pending = " 真题记录保留在云端，准备题库后可再次同步。" if stats["study_pending"] else ""
            self.status.setText(
                f"双向同步完成（{target}）。已合并 {stats['sessions']} 次练习、{stats['vocab_changed']} 条词卡变更与拼写进度。{pending}"
            )
        else:
            self.status.setText(f"云端初始化并上传完成（{target}），现可在网页端直接登录同步。")
