"""Native dialogs for exchanging local records and installing a verified update."""
import hashlib
import os
import subprocess

from PySide6.QtCore import QThreadPool, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QProgressBar, QVBoxLayout

from lan import Pairing, Share, addresses, current_snapshot, exchange, merge_snapshot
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
        self.resize(735, 495)
        self.share = None
        self.incoming = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(12)
        layout.addWidget(label("局域网同步", "Title"))
        layout.addWidget(label("两台电脑连接同一网络。交换练习记录、错题、收藏、标记和词卡。涉及 ESQ 记录时，请先在两台电脑导入相同题库。", "Muted"))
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
        if os.name != "nt" or not choose(self, "将打开安装程序并退出英语研习室。现在安装更新？", "软件更新"):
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
