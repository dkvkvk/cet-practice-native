"""Search and dispatch the commands exposed by the main window."""
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from ui import button, label, toolbar


@dataclass(frozen=True)
class Command:
    title: str
    kind: str
    run: Callable[[], None]
    tags: str = ""


def search_commands(commands, query, limit=12):
    tokens = query.lower().split()
    if not tokens:
        return list(commands)[:limit]

    def score(value, token):
        if value == token:
            return 0
        if value.startswith(token):
            return 1
        if token in value:
            return 2
        match = iter(value)
        if all(any(char == current for current in match) for char in token):
            return 3
        return float("inf")

    ranked = []
    for index, command in enumerate(commands):
        title, tags = command.title.lower(), command.tags.lower()
        rank = sum(min(score(title, token), 2 + score(tags, token)) for token in tokens)
        if rank < float("inf"):
            ranked.append((rank, index, command))
    return [command for _, _, command in sorted(ranked)[:limit]]


class CommandPalette(QDialog):
    def __init__(self, parent, commands):
        super().__init__(parent)
        self.commands = commands
        self.results = []
        self.chosen = None
        self.setWindowTitle("命令面板")
        self.resize(555, 490)
        body = QVBoxLayout(self)
        body.setContentsMargins(18, 16, 18, 16)
        body.addLayout(toolbar(label("命令面板", "Heading"), None, button("关闭", self.reject, "Quiet")))
        self.search = QLineEdit(placeholderText="栏目、试卷、词条或动作")
        self.search.setAccessibleName("搜索命令")
        self.search.textChanged.connect(self.refresh)
        self.search.returnPressed.connect(self.choose)
        self.search.installEventFilter(self)
        body.addWidget(self.search)
        self.list = QListWidget()
        self.list.setAccessibleName("命令结果")
        self.list.itemActivated.connect(lambda _: self.choose())
        self.list.itemClicked.connect(lambda _: self.choose())
        body.addWidget(self.list, 1)
        self.empty = label("没有匹配结果", "Muted")
        body.addWidget(self.empty)
        self.refresh()
        self.search.setFocus()

    def refresh(self):
        self.results = search_commands(self.commands, self.search.text())
        self.list.clear()
        for command in self.results:
            row = QListWidgetItem(f"{command.title}  ·  {command.kind}")
            self.list.addItem(row)
        self.empty.setVisible(not self.results)
        self.list.setCurrentRow(0)

    def choose(self):
        index = self.list.currentRow()
        if 0 <= index < len(self.results):
            self.chosen = self.results[index]
            self.accept()

    def eventFilter(self, watched, event):
        if watched is self.search and event.type() == QEvent.Type.KeyPress and self.results:
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                direction = 1 if event.key() == Qt.Key.Key_Down else -1
                self.list.setCurrentRow((self.list.currentRow() + direction) % len(self.results))
                return True
        return super().eventFilter(watched, event)
