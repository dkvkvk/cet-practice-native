"""First-run welcome guide for 素笺研习 · Verba Folio."""

from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from runtime import EXAMS
from sync_help import SyncHelp, WEB_SYNC_URL, open_url
from ui import ChoiceBox, box, button, label, opened_file, toolbar

GUIDE_VERSION = 1
PREF_KEY = "onboarding_version"
CONTENT_RELEASE_URL = "https://github.com/dkvkvk/cet-practice-native/releases/tag/cet-content-v1.5.0"


def guide_pending(prefs):
    return int(prefs.get(PREF_KEY) or 0) < GUIDE_VERSION


def mark_guide_seen(window):
    window.prefs[PREF_KEY] = GUIDE_VERSION
    window.save_prefs()


def _tip_card(title, text, action=None):
    card, body = box("Card", 13, 4)
    if action is not None:
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(label(title, "RowTitle"), 1)
        caption, handler = action
        head.addWidget(button(caption, handler, "Quiet"))
        body.addLayout(head)
    else:
        body.addWidget(label(title, "RowTitle"))
    body.addWidget(label(text, "Muted"))
    return card


def _grid(cards, columns=2):
    holder = QWidget()
    grid = QGridLayout(holder)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(10)
    grid.setVerticalSpacing(10)
    for index, card in enumerate(cards):
        grid.addWidget(card, index // columns, index % columns)
    for column in range(columns):
        grid.setColumnStretch(column, 1)
    return holder


class WelcomeGuide(QDialog):
    """A short, skippable, multi-step introduction shown on first launch.

    It can be reopened at any time from 书斋设置 → 关于与更新 → 使用指引.
    """

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.next_action = None
        self.setWindowTitle("使用指引 · 素笺研习")
        self.setModal(True)
        self.resize(800, 650)
        self.setMinimumSize(680, 580)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 18)
        outer.setSpacing(12)

        self.kicker = label("", "Kicker")
        outer.addWidget(self.kicker)
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)

        self.dots = QHBoxLayout()
        self.dots.setSpacing(6)
        self.dot_labels = []

        builders = (self._welcome_page, self._bank_page, self._navigation_page, self._practice_page, self._data_page)
        for build in builders:
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(11)
            build(layout)
            layout.addStretch(1)
            self.pages.addWidget(page)
            dot = QLabel("●")
            dot.setAccessibleName("指引进度")
            self.dot_labels.append(dot)
            self.dots.addWidget(dot)

        self.skip = button("跳过指引", self.reject, "Quiet")
        keep_space = self.skip.sizePolicy()
        keep_space.setRetainSizeWhenHidden(True)
        self.skip.setSizePolicy(keep_space)
        self.back = button("上一步", lambda: self.show_step(self.pages.currentIndex() - 1))
        self.forward = button("下一步", self.advance, "Primary")
        self.forward.setDefault(True)
        footer = QHBoxLayout()
        footer.addWidget(self.skip)
        footer.addStretch(1)
        footer.addLayout(self.dots)
        footer.addStretch(1)
        footer.addWidget(self.back)
        footer.addWidget(self.forward)
        outer.addLayout(footer)
        self.show_step(0)

    # ----- pages -----------------------------------------------------------------------------------------------
    def _welcome_page(self, layout):
        layout.addWidget(label("欢迎使用素笺研习", "Title"))
        layout.addWidget(label("面向四级、六级和考研的英语备考工具：真题练习、听力专项、错题复盘与离线词卡，"
                               "所有记录都保存在本机。花一分钟了解基本用法，随时可以跳过。", "Muted"))
        card, body = box("FocusPanel", 18, 10)
        body.addWidget(label("先选择你要准备的考试", "Heading"))
        body.addWidget(label("之后也可以在左侧栏顶部的「考试范围」随时切换。", "Muted"))
        self.exam_choice = ChoiceBox()
        self.exam_choice.setAccessibleName("指引中的考试范围")
        for key, name in EXAMS.items():
            if key != "esq":
                self.exam_choice.addItem(name, key)
        current = self.exam_choice.findData(self.window.exam)
        self.exam_choice.setCurrentIndex(current if current >= 0 else self.exam_choice.findData("cet6"))
        self.exam_choice.setFixedWidth(260)
        body.addLayout(toolbar(self.exam_choice, None))
        layout.addWidget(card)

    def _bank_page(self, layout):
        layout.addWidget(label("准备题库", "Title"))
        layout.addWidget(label("背单词无需下载，打开即可开始。做真题前需要先准备一次题库，之后可完全离线练习。", "Muted"))
        mib = self.window.content.bank_download_bytes() / (1024 * 1024)
        size = f"，约 {mib:.0f} MiB" if mib >= 1 else ""
        layout.addWidget(_grid([
            _tip_card("方式一 · 在线下载", f"从 GitHub 下载题库{size}，中断后会自动续传。"),
            _tip_card("方式二 · 本地素材包", "网络不好时，可先从网页下载题库 / 听力 ZIP 再导入，文件需保留在原位置。",
                      ("下载 ZIP ↗", lambda: open_url(CONTENT_RELEASE_URL))),
            _tip_card("方式三 · 导入 ESQ", "已有自己的 ESQ 1.0 / 1.1 题库，可直接导入练习。",
                      ("导入 ESQ…", self.window.choose_esq)),
            _tip_card("听力录音", "听力不随题库下载，第一次播放某套听力时自动按套下载并缓存。",
                      ("去听音辨微 →", lambda: self.go_page("listening"))),
        ]))
        card, body = box("FocusPanel", 16, 8)
        self.bank_status = label("", "Muted")
        body.addWidget(self.bank_status)
        self.download = button("立即下载题库", self.start_download, "Primary")
        self.archive = button("选择本地素材包", self.window.choose_archive)
        self.esq = button("导入 ESQ", self.window.choose_esq)
        body.addLayout(toolbar(self.download, self.archive, self.esq,
                               button("离线素材发布页 ↗", lambda: open_url(CONTENT_RELEASE_URL), "Quiet"), None))
        layout.addWidget(card)

    def _navigation_page(self, layout):
        layout.addWidget(label("认识左侧栏", "Title"))
        layout.addWidget(label("所有功能都在左侧导航中，点卡片右上角「前往」可直接打开对应页面。", "Muted"))
        entries = (
            ("today", "今日日课", "按 10 / 20 分钟给出今天该做的事：到期词卡、待复盘错题、未完成听力。"),
            ("words", "拾词温故", "离线词卡间隔复习，可自建或批量导入单词本，真题划词能保存原句。"),
            ("listening", "听音辨微", "整套听力练习，支持倍速、篇目跳转；「精听与听写」可做 A–B 循环。"),
            ("papers", "真题文库", "按年份、卷别、进度筛选；整卷练习、随机篇目或在「更多」里开限时模考。"),
            ("review", "错题拾遗", "错题本、收藏、标记与练习历史，可按错误次数排序集中重做。"),
            ("study", "学情析微", "近 7 / 30 天的题型正确率与模考用时，找出薄弱项继续练。"),
            ("assistant", "AI 研习助教", "配置模型后可讲解题目、整理词卡、生成复习安排（可选）。"),
            ("settings", "书斋设置", "主题配色与字体、本地素材、备份同步与检查更新。"),
        )
        layout.addWidget(_grid([_tip_card(title, text, ("前往 →", lambda k=key: self.go_page(k))) for key, title, text in entries]))

    def _practice_page(self, layout):
        layout.addWidget(label("做题小技巧", "Title"))
        layout.addWidget(label("几个容易被忽略但很好用的功能：", "Muted"))
        layout.addWidget(_grid([
            _tip_card("划词标记", "在题目原文中选中文字即可标记、收藏或加入单词本，复习时可跳回原题。"),
            _tip_card("收藏与笔记", "给难题加收藏和笔记，在「错题拾遗」统一查看。",
                      ("去错题拾遗 →", lambda: self.go_page("review"))),
            _tip_card("限时模考", "真题文库 → 更多 → 限时模考，可设分区倒计时，到时自动切换与交卷。",
                      ("去真题文库 →", lambda: self.go_page("papers"))),
            _tip_card("随时续做", "练习中途关闭会自动保存进度，下次点「继续练习」即可。"),
            _tip_card("原卷 PDF", "在书斋设置中指定 PDF 目录后，可从题内直接打开原卷。",
                      ("设置目录 →", lambda: self.go_page("settings", 0))),
            _tip_card("向 AI 提问", "题目和词卡旁的 AI 按钮会把上下文带入助教，方便追问解析。",
                      ("打开助教 →", lambda: self.go_page("assistant"))),
        ]))

    def _data_page(self, layout):
        layout.addWidget(label("数据与同步", "Title"))
        layout.addWidget(label("学习记录只保存在你的电脑上，覆盖安装新版本后会继续保留。", "Muted"))

        c_loc = _tip_card("数据位置", f"{self.window.content.profile}\n可在书斋设置 → 本地资源 →「打开数据目录」查看。",
                          ("打开目录", lambda: opened_file(self.window.content.profile)))
        c_bak = _tip_card("备份与恢复", "书斋设置 → 备份与同步，可导出 / 合并练习进度、错题、笔记和词卡。",
                          ("前往设置 →", lambda: self.go_page("settings", 2)))
        c_sync = _tip_card("多设备 / 网页版同步", "支持局域网配对同步，或通过 GitHub 私密仓库 / Gist 与网页版互通。")
        c_sync.layout().addLayout(toolbar(
            button("局域网同步", lambda: self.open_sync_dialog("lan"), "Quiet"),
            button("GitHub 云端同步", lambda: self.open_sync_dialog("cloud"), "Quiet"),
            button("打开网页版 ↗", lambda: open_url(WEB_SYNC_URL), "Quiet"),
            None,
        ))
        c_again = _tip_card("再次查看本指引", "书斋设置 → 关于与更新 →「使用指引」。",
                            ("前往页面 →", lambda: self.go_page("settings", 3)))
        layout.addWidget(_grid([c_loc, c_bak, c_sync, c_again]))

        card, body = box("FocusPanel", 16, 8)
        body.addWidget(label("准备好了？", "Heading"))
        body.addWidget(label("点击「开始学习」进入今日日课。如需迁移旧电脑记录或与网页版互通，可先查看详细同步教程。", "Muted"))
        body.addLayout(toolbar(
            button("数据互传帮助（含图文教程）", lambda: SyncHelp(self, "overview", window=self.window).exec()),
            button("直接配置 GitHub 网页互通 →", lambda: self.open_sync_dialog("cloud"), "Quiet"),
            None,
        ))
        layout.addWidget(card)

    # ----- behaviour -------------------------------------------------------------------------------------------
    def go_page(self, section, settings_tab=None):
        if self.pages.currentIndex() == 0:
            self.apply_exam()
        mark_guide_seen(self.window)
        def work():
            self.window.go(section)
            if section == "settings" and settings_tab is not None:
                self.window.preferences.tabs.setCurrentIndex(settings_tab)
        self.next_action = work
        self.accept()

    def open_sync_dialog(self, kind):
        if self.pages.currentIndex() == 0:
            self.apply_exam()
        mark_guide_seen(self.window)
        def work():
            self.window.go("settings")
            self.window.preferences.tabs.setCurrentIndex(2)
            if kind == "lan":
                self.window.show_lan()
            elif kind == "cloud":
                self.window.show_cloud_sync()
        self.next_action = work
        self.accept()

    def refresh_bank_status(self):
        api = self.window.api
        if api.client is not None and api.public_ready:
            self.bank_status.setText("✓ 题库已就绪，可以直接开始练习。")
            ready = True
        elif self.window.job:
            self.bank_status.setText("题库正在下载，可以继续浏览指引，进度显示在「真题文库」页面。")
            ready = True
        else:
            self.bank_status.setText("现在下载或稍后在「真题文库」页面点「下载题库」都可以。")
            ready = False
        self.download.setEnabled(not ready)
        self.archive.setEnabled(not self.window.job)

    def start_download(self):
        if not self.window.job and not self.window.api.public_ready:
            self.window.prepare()
        self.refresh_bank_status()

    def apply_exam(self):
        exam = self.exam_choice.currentData()
        if exam and exam != self.window.exam:
            self.window.selector.setCurrentIndex(self.window.selector.findData(exam))

    def show_step(self, index):
        count = self.pages.count()
        index = min(max(0, index), count - 1)
        if self.pages.currentIndex() == 0 and index != 0:
            self.apply_exam()
        self.pages.setCurrentIndex(index)
        self.kicker.setText(f"第 {index + 1} / {count} 步")
        self.back.setEnabled(index > 0)
        last = index == count - 1
        self.forward.setText("开始学习" if last else "下一步")
        self.skip.setVisible(not last)
        for position, dot in enumerate(self.dot_labels):
            dot.setObjectName("Kicker" if position == index else "Muted")
            dot.style().unpolish(dot)
            dot.style().polish(dot)
        if index == 1:
            self.refresh_bank_status()

    def advance(self):
        index = self.pages.currentIndex()
        if index + 1 < self.pages.count():
            self.show_step(index + 1)
        else:
            self.accept()

    def done(self, result):
        if self.pages.currentIndex() == 0:
            self.apply_exam()
        mark_guide_seen(self.window)
        super().done(result)
