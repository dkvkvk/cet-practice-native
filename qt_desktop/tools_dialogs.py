"""Native dialogs for exchanging local records and installing a verified update."""
import hashlib
import os
import subprocess

from PySide6.QtCore import QThreadPool, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QDialog, QFormLayout, QLineEdit, QProgressBar, QVBoxLayout

from assistant import protect
from cloud_sync import DEFAULT_REPO_PATH, PAGES_URL, apply_remote_payload, build_sync_payload, pull_remote, push_remote, verify_token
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
    """GitHub private Gist / private repo cloud sync shared with the Verba Folio web edition."""

    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("GitHub 云端同步 · 网页互通")
        self.resize(740, 670)
        saved = dict(window.prefs.get("cloud_sync") or {})
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(11)
        layout.addWidget(label("GitHub 云端同步（桌面端 ↔ 网页版互通）", "Title"))
        layout.addWidget(label("使用 GitHub Personal Access Token（需勾选 gist 或 repo 权限）登录，借用免费私密 Gist 或私有仓库跨端互通学习记录与生词本。", "Muted"))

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
        idx = self.mode_choice.findData(saved.get("mode", "gist"))
        self.mode_choice.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow(label("存储后端"), self.mode_choice)

        self.token_input = QLineEdit(protect(saved.get("token_enc", ""), decrypt=True))
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.setPlaceholderText("ghp_... 或 github_pat_...（仅使用 Windows DPAPI 本机加密保存）")
        form.addRow(label("GitHub Token"), self.token_input)
        self.token_link_btn = button("获取 Token（自动勾选权限）↗",
                                     lambda: open_token_page(self.mode_choice.currentData() or "gist"), "Quiet")
        form.addRow(label(""), toolbar(
            self.token_link_btn,
            button("管理 / 删除已有 Token ↗", lambda: open_url(TOKENS_MANAGE_URL), "Quiet"),
            None,
        ))

        self.gist_input = QLineEdit(saved.get("gist_id", ""))
        self.gist_input.setPlaceholderText("可留空；首次同步自动创建私密 verba-folio-sync.json")
        self.gist_label = label("Gist ID")
        form.addRow(self.gist_label, self.gist_input)

        self.repo_input = QLineEdit(saved.get("repo", ""))
        self.repo_input.setPlaceholderText("owner/repo（例如 alice/verba-folio-data，请先在 GitHub 建好私有仓库）")
        self.repo_label = label("私有仓库")
        form.addRow(self.repo_label, self.repo_input)

        self.branch_input = QLineEdit(saved.get("branch", "main") or "main")
        self.branch_label = label("分支")
        form.addRow(self.branch_label, self.branch_input)

        card_body.addLayout(form)
        layout.addWidget(card)

        self.account_label = label(
            f"已验证账号：@{saved['user']}" if saved.get("user") else "尚未验证 GitHub 账号；请填写 Token 后点击「验证并保存」。",
            "Muted",
        )
        layout.addWidget(self.account_label)
        self.status = label("就绪。", "Muted")
        layout.addWidget(self.status)

        self.verify_btn = button("验证并保存", self.verify_and_save)
        self.sync_btn = button("双向同步（推荐）", self.two_way_sync, "Primary")
        self.pull_btn = button("仅拉取并合并", self.pull_only)
        self.push_btn = button("仅上传本机", self.push_only)
        self.web_btn = button("打开网页版「云端互通」↗", lambda: open_url(WEB_SYNC_URL))
        layout.addLayout(toolbar(self.verify_btn, self.sync_btn, self.pull_btn, self.push_btn, self.web_btn, None))
        layout.addStretch(1)

        self.mode_choice.currentIndexChanged.connect(self._toggle_mode_fields)
        self._toggle_mode_fields()

    def _toggle_mode_fields(self):
        is_repo = (self.mode_choice.currentData() or "gist") == "repo"
        self.gist_label.setVisible(not is_repo)
        self.gist_input.setVisible(not is_repo)
        self.repo_label.setVisible(is_repo)
        self.repo_input.setVisible(is_repo)
        self.branch_label.setVisible(is_repo)
        self.branch_input.setVisible(is_repo)
        self.new_repo_btn.setVisible(is_repo)
        if is_repo:
            self.create_token_btn.setText("创建仓库 Token (repo) ↗")
            self.token_link_btn.setText("获取仓库 Token (repo) ↗")
            self.guide_hint.setText(
                "1. 先在 GitHub 新建一个 Private 仓库（可点右上角「新建私有仓库」），再点「创建仓库 Token」生成带 repo 权限的令牌。\n"
                "2. 粘贴 Token，填写 owner/repo 和分支（默认 main），点「验证并保存」。\n"
                "3. 点「双向同步（推荐）」，再点右下角「打开网页版」填入同一 Token 与仓库即可互通。"
            )
        else:
            self.create_token_btn.setText("创建 Gist Token (gist) ↗")
            self.token_link_btn.setText("获取 Gist Token (gist) ↗")
            self.guide_hint.setText(
                "1. 点「创建 Gist Token」打开 GitHub，拉到页面底部点 Generate token，复制 ghp_ 开头的令牌（只显示一次）。\n"
                "2. 粘贴到下方 GitHub Token，Gist ID 留空，点「验证并保存」。\n"
                "3. 点「双向同步（推荐）」自动创建私密 verba-folio-sync.json；点右下角「打开网页版」填入同一 Token 即可互通。"
            )

    def _config(self):
        saved = dict(self.window.prefs.get("cloud_sync") or {})
        return {
            "mode": self.mode_choice.currentData() or "gist",
            "gist_id": self.gist_input.text().strip(),
            "repo": self.repo_input.text().strip(),
            "branch": self.branch_input.text().strip() or "main",
            "path": saved.get("path") or DEFAULT_REPO_PATH,
            "user": saved.get("user", ""),
        }

    def _persist(self, cfg, token, *, user=None, gist_id=None):
        stored = dict(self.window.prefs.get("cloud_sync") or {})
        stored.update({
            "mode": cfg["mode"],
            "gist_id": gist_id if gist_id is not None else cfg["gist_id"],
            "repo": cfg["repo"],
            "branch": cfg["branch"],
            "path": cfg.get("path") or DEFAULT_REPO_PATH,
        })
        if user is not None:
            stored["user"] = user
        clean_token = token.strip()
        if clean_token:
            stored["token_enc"] = protect(clean_token)
        self.window.prefs["cloud_sync"] = stored
        self.window.save_prefs()
        if stored.get("gist_id") and self.gist_input.text().strip() != stored["gist_id"]:
            self.gist_input.setText(stored["gist_id"])
        return stored

    def _require_token(self):
        token = self.token_input.text().strip()
        if not token:
            raise RuntimeError("请先填写 GitHub Personal Access Token。")
        return token

    def set_busy(self, busy):
        for btn in (self.verify_btn, self.sync_btn, self.pull_btn, self.push_btn):
            btn.setEnabled(not busy)

    def verify_and_save(self):
        try:
            token = self._require_token()
        except RuntimeError as error:
            self.status.setText(str(error))
            return
        cfg = self._config()
        self.run_job(lambda progress, stop: verify_token(token), lambda info: self._verified(cfg, token, info))

    def _verified(self, cfg, token, info):
        login = info.get("login") or ""
        self._persist(cfg, token, user=login)
        self.account_label.setText(f"已验证账号：@{login}（设置已加密保存至本机）")
        self.status.setText("GitHub 身份验证成功。")

    def pull_only(self):
        try:
            token = self._require_token()
        except RuntimeError as error:
            self.status.setText(str(error))
            return
        cfg = self._persist(self._config(), token)
        self.run_job(lambda progress, stop: pull_remote(cfg, token), lambda res: self._pulled(cfg, token, res))

    def _pulled(self, cfg, token, remote):
        try:
            if remote.get("gist_id"):
                self._persist(cfg, token, gist_id=remote["gist_id"])
            payload = remote.get("payload")
            if not payload:
                self.status.setText("云端尚无同步文件，可点击「双向同步」或「仅上传本机」初始化云端数据。")
                return
            stats = apply_remote_payload(self.window, payload)
        except Exception as error:
            self.status.setText(f"无法合并云端学习记录。{error}")
            return
        pending = " 请在准备题库后再次同步真题记录。" if stats["study_pending"] else ""
        self.status.setText(
            f"已合并 {stats['sessions']} 次练习、{stats['vocab_changed']} 条词卡变更与拼写进度。{pending}"
        )

    def push_only(self):
        try:
            token = self._require_token()
        except RuntimeError as error:
            self.status.setText(str(error))
            return
        try:
            cfg = self._persist(self._config(), token)
            payload = build_sync_payload(self.window, user_login=cfg.get("user", ""))
        except Exception as error:
            self.status.setText(f"无法准备上传的学习记录。{error}")
            return
        self.run_job(lambda progress, stop: push_remote(cfg, token, payload), lambda res: self._pushed(cfg, token, res))

    def _pushed(self, cfg, token, result):
        if result.get("gist_id"):
            self._persist(cfg, token, gist_id=result["gist_id"])
        target = result.get("repo") or f"Gist {result.get('gist_id', '')[:8]}"
        self.status.setText(f"已将本机最新记录上传至 GitHub（{target}），网页端登录同一账号即可读取。")

    def two_way_sync(self):
        try:
            token = self._require_token()
        except RuntimeError as error:
            self.status.setText(str(error))
            return
        cfg = self._persist(self._config(), token)
        self.run_job(lambda progress, stop: pull_remote(cfg, token), lambda res: self._finish_two_way(cfg, token, res))

    def _finish_two_way(self, cfg, token, remote):
        try:
            if remote.get("gist_id"):
                cfg = self._persist(cfg, token, gist_id=remote["gist_id"])
            remote_payload = remote.get("payload")
            stats = apply_remote_payload(self.window, remote_payload)
            merged_payload = build_sync_payload(self.window, user_login=cfg.get("user", ""), existing_remote=remote_payload)
        except Exception as error:
            self.status.setText(f"双向同步未完成。{error}")
            return
        self.run_job(
            lambda progress, stop: push_remote(cfg, token, merged_payload, sha=remote.get("sha")),
            lambda res: self._two_way_done(cfg, token, stats, res),
        )

    def _two_way_done(self, cfg, token, stats, result):
        if result.get("gist_id"):
            self._persist(cfg, token, gist_id=result["gist_id"])
        target = result.get("repo") or f"Gist {result.get('gist_id', '')[:8]}"
        if stats.get("merged"):
            pending = " 真题记录保留在云端，准备题库后可再次同步。" if stats["study_pending"] else ""
            self.status.setText(
                f"双向同步完成（{target}）。已合并 {stats['sessions']} 次练习、{stats['vocab_changed']} 条词卡变更与拼写进度。{pending}"
            )
        else:
            self.status.setText(f"云端初始化并上传完成（{target}），现可在网页端直接登录同步。")
