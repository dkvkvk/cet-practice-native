"""In-app help for moving study records between devices (backup file, LAN pairing, GitHub cloud sync)."""

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QScrollArea, QTabWidget, QVBoxLayout, QWidget

from ui import box, button, label, toolbar

TOKEN_URLS = {
    "gist": "https://github.com/settings/tokens/new?scopes=gist&description=Verba%20Folio%20Sync",
    "repo": "https://github.com/settings/tokens/new?scopes=repo&description=Verba%20Folio%20Sync",
}
NEW_REPO_URL = "https://github.com/new"
WEB_URL = "https://dkvkvk.github.io/cet-practice-native/"
TOPICS = ("overview", "backup", "lan", "cloud")


def open_token_page(mode="gist"):
    QDesktopServices.openUrl(QUrl(TOKEN_URLS.get(mode, TOKEN_URLS["gist"])))


def step_card(number, title, text):
    card, body = box("Card", 14, 4)
    head = QHBoxLayout()
    head.setSpacing(10)
    badge = label(str(number), "Kicker")
    badge.setWordWrap(False)
    head.addWidget(badge)
    head.addWidget(label(title, "RowTitle"), 1)
    body.addLayout(head)
    body.addWidget(label(text, "Muted"))
    return card


def info_card(title, text):
    card, body = box("Card", 14, 4)
    body.addWidget(label(title, "RowTitle"))
    body.addWidget(label(text, "Muted"))
    return card


def tips_card(title, tips):
    card, body = box("AudioShelf", 14, 5)
    body.addWidget(label(title, "RowTitle"))
    for tip in tips:
        body.addWidget(label("· " + tip, "Muted"))
    return card


class SyncHelp(QDialog):
    """Step-by-step help for the three ways of exchanging study data."""

    def __init__(self, parent=None, topic="overview"):
        super().__init__(parent)
        self.setWindowTitle("数据互传帮助 · 素笺研习")
        self.resize(760, 640)
        self.setMinimumSize(620, 520)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 22, 26, 18)
        outer.setSpacing(10)
        outer.addWidget(label("数据互传帮助", "Title"))
        outer.addWidget(label("把练习记录、错题、收藏、笔记、标记和词卡带到另一台电脑或网页版。三种方式都是「合并」，"
                              "不会清空对方已有的记录。", "Muted"))
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        for key, title, build in (("overview", "怎么选", self._overview), ("backup", "备份文件", self._backup),
                                  ("lan", "局域网同步", self._lan), ("cloud", "GitHub 云端同步", self._cloud)):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            inner = QWidget()
            layout = QVBoxLayout(inner)
            layout.setContentsMargins(0, 14, 8, 8)
            layout.setSpacing(10)
            build(layout)
            layout.addStretch(1)
            scroll.setWidget(inner)
            self.tabs.addTab(scroll, title)
        self.tabs.setCurrentIndex(TOPICS.index(topic) if topic in TOPICS else 0)
        outer.addLayout(toolbar(None, button("知道了", self.accept, "Primary")))

    def _goto(self, topic):
        return lambda: self.tabs.setCurrentIndex(TOPICS.index(topic))

    def _overview(self, layout):
        layout.addWidget(label("按场景选择互传方式", "Heading"))
        rows = (
            ("备份文件 · 最简单", "换电脑、重装系统、长期存档。导出一个 .json 文件，用 U 盘、网盘或聊天工具拷过去再导入，不需要两台电脑同时在线。", "backup"),
            ("局域网同步 · 当面互传", "两台 Windows 电脑在同一个 Wi‑Fi / 路由器下，用一次性配对码直接交换，数据不经过任何云端。", "lan"),
            ("GitHub 云端同步 · 跨设备 / 网页版", "桌面版与网页版互通，或在宿舍、家里等不同地点的电脑之间接力。需要一个 GitHub 账号和访问令牌（Token）。", "cloud"),
        )
        for title, text, topic in rows:
            card, body = box("Card", 14, 6)
            body.addWidget(label(title, "RowTitle"))
            body.addWidget(label(text, "Muted"))
            body.addLayout(toolbar(button("查看步骤 →", self._goto(topic), "Quiet"), None))
            layout.addWidget(card)
        layout.addWidget(tips_card("会同步哪些内容", [
            "会同步：练习进度与历史、错题、收藏、笔记、文字标记、单词本与词卡复习进度。",
            "不会同步：题库与听力录音（每台电脑各自下载）、AI 模型配置与密钥、界面主题设置。",
            "使用 ESQ 自定义题库时，请先在两台电脑导入同一份 ESQ，再同步相关记录。",
        ]))

    def _backup(self, layout):
        layout.addWidget(label("用备份文件互传", "Heading"))
        steps = (
            ("导出备份", "在本机打开「书斋设置 → 备份与同步」，点「导出备份」，保存为 .json 文件（文件名默认带日期）。"),
            ("拷贝文件", "用 U 盘、网盘、邮件或聊天工具把这个文件发到另一台电脑。"),
            ("准备题库", "在另一台电脑先到「真题文库」下载题库（导入练习记录需要题库；只有词卡时可跳过）。"),
            ("导入并合并", "在另一台电脑打开「书斋设置 → 备份与同步」，点「导入并合并」，选择该文件即可。"),
        )
        for index, (title, text) in enumerate(steps, 1):
            layout.addWidget(step_card(index, title, text))
        layout.addWidget(tips_card("小提示", [
            "导入是合并：本机原有记录会保留，重复的记录不会被导入两次。",
            "支持与网页版双向文件互传：桌面版「导出备份」的 JSON 可在网页版「云端互通 → 离线文件互传」导入；网页版「导出互通 JSON」也可在桌面版「导入并合并」读取。",
            "仅包含词卡的备份可随时导入；包含真题练习记录时，需先在桌面版下载题库。",
            "建议定期导出一份备份，放在网盘里留存。",
        ]))

    def _lan(self, layout):
        layout.addWidget(label("用局域网同步（两台电脑）", "Heading"))
        steps = (
            ("连接同一网络", "两台电脑连接同一个 Wi‑Fi 或路由器，都打开「书斋设置 → 备份与同步 → 局域网同步」。"),
            ("电脑 A：开启配对", "在「本机地址」中选择与对方同一网段的地址（通常以 192.168. 或 10. 开头），点「开启配对」，再点「复制配对码」。"),
            ("把配对码发给电脑 B", "通过微信、QQ 等发送。配对码只能使用一次，5 分钟后过期，过期后重新开启即可。"),
            ("电脑 B：交换记录", "把配对码粘贴到「使用配对码」输入框，点「交换记录」。两台电脑会同时收到对方的记录。"),
            ("双方确认合并", "两边都会提示「已收到 … 次练习记录」，各自点「合并收到的记录」后完成。"),
        )
        for index, (title, text) in enumerate(steps, 1):
            layout.addWidget(step_card(index, title, text))
        layout.addWidget(tips_card("连不上怎么办", [
            "第一次开启配对时如果弹出 Windows 防火墙提示，请允许「专用网络」访问。",
            "电脑有多个地址（如虚拟网卡、VPN）时，换一个与对方同网段的地址再试。",
            "校园网、酒店等公共 Wi‑Fi 常会隔离设备，可改用手机热点，或者改用备份文件。",
            "传输经过加密，并用配对码里的密钥验证对方身份；不要把配对码发给不认识的人。",
        ]))

    def _cloud(self, layout):
        layout.addWidget(label("用 GitHub 云端同步（桌面版 ↔ 网页版 / 多台电脑）", "Heading"))
        layout.addWidget(label("记录保存在你自己 GitHub 账号下的私密 Gist（或私有仓库）中，只有持有令牌的设备能读写。", "Muted"))
        token_card = step_card(2, "创建访问令牌（Token）",
                               "点下方按钮打开 GitHub 的创建页面（已自动勾选 gist 权限）。Note 随便填，Expiration 选择有效期，"
                               "拉到页面底部点「Generate token」，复制以 ghp_ 开头的字符串。它只显示一次，请先粘贴到程序里。")
        token_card.layout().addLayout(toolbar(button("创建 Gist 令牌", lambda: open_token_page("gist"), "Primary"),
                                              button("创建仓库令牌（私有仓库方式）", lambda: open_token_page("repo")), None))
        steps = [
            step_card(1, "准备 GitHub 账号", "没有账号的话，先在 github.com 免费注册并登录。"),
            token_card,
            step_card(3, "在桌面版登录", "打开「书斋设置 → 备份与同步 → GitHub 云端同步」，存储后端选择「私密 Gist」，"
                                      "粘贴 Token，点「验证并保存」。Gist ID 可以留空。"),
            step_card(4, "首次双向同步", "点「双向同步（推荐）」。第一次会在你的账号下自动创建私密文件 verba-folio-sync.json。"),
            step_card(5, "在网页版或另一台电脑登录", "网页版：打开「云端互通」页面；另一台电脑：同样打开 GitHub 云端同步。"
                                                "填入同一个 Token，点「双向同步」，记录就会合并过来。"),
        ]
        for card in steps:
            layout.addWidget(card)
        layout.addLayout(toolbar(button("打开网页版", lambda: QDesktopServices.openUrl(QUrl(WEB_URL))), None))
        layout.addWidget(tips_card("按钮有什么区别", [
            "双向同步：先拉取云端并合并到本机，再把合并后的结果上传。日常使用只点这个即可。",
            "仅拉取并合并：只把云端记录合并到本机，不修改云端。",
            "仅上传本机：用本机记录更新云端文件，适合第一次初始化。",
            "建议在换设备学习前后各点一次「双向同步」。",
        ]))
        layout.addWidget(tips_card("私有仓库方式（可选）", [
            "先在 GitHub 新建一个 Private 仓库（如 yourname/verba-folio-data），并创建带 repo 权限的令牌。",
            "存储后端选择「私有仓库」，填写 owner/repo 和分支（默认 main）。桌面版与网页版要填写相同的仓库。",
        ]))
        layout.addLayout(toolbar(button("新建私有仓库", lambda: QDesktopServices.openUrl(QUrl(NEW_REPO_URL)), "Quiet"), None))
        layout.addWidget(tips_card("安全与常见问题", [
            "桌面版用 Windows DPAPI 加密保存令牌；网页版只保存在当前浏览器中，在公用电脑上用完请清除浏览器数据。",
            "令牌泄露或不再使用时，可在 GitHub「Settings → Developer settings → Personal access tokens」中随时删除。",
            "提示 401 / Bad credentials：令牌错误或已过期，请重新创建。提示 404：仓库名写错或令牌没有 repo 权限。",
            "访问 GitHub 不稳定时，可改用局域网同步或备份文件。",
        ]))
