from pathlib import Path

import requests
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from mc_manager import Worker
from mods import Market, Store


class Task(Worker):
    result = pyqtSignal(object)

    def __init__(self, action):
        super().__init__()
        self.action = action

    def execute(self):
        try:
            result = self.action()
        except requests.Timeout as exc:
            raise ValueError("A Modrinth nem válaszolt időben. Próbáld újra.") from exc
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 429:
                raise ValueError("Túl sok kérés érkezett a Modrinthhez. Kis idő múlva próbáld újra.") from exc
            raise
        except requests.ConnectionError as exc:
            raise ValueError(f"A Modrinth nem érhető el. Ellenőrizd a kapcsolatot. {exc}") from exc
        self.result.emit(result)


class ModPanel(QWidget):
    busyChanged = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.task = self.store = None
        self.allow_changes = True
        self.context = None
        self.needs_search = True
        self.rows = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scope = QLabel()
        self.scope.setObjectName("section")
        layout.addWidget(self.scope)
        self.tabs = tabs = QTabWidget()
        layout.addWidget(tabs)
        installed, browse = QWidget(), QWidget()
        tabs.addTab(browse, "Modrinth")
        tabs.addTab(installed, "Saját modok")
        mine, market = QVBoxLayout(installed), QVBoxLayout(browse)
        self.library, self.hits = QListWidget(), QListWidget()
        mine.addWidget(self.library)
        self.toggle = QPushButton("Bekapcsolás")
        self.delete = QPushButton("Eltávolítás")
        self.importer = QPushButton("JAR importálása…")
        self.toggle.clicked.connect(lambda: self.modify(False))
        self.delete.clicked.connect(lambda: self.modify(True))
        self.importer.clicked.connect(self.import_file)
        self.buttons(mine, self.importer, self.toggle, self.delete)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Mod neve a Modrinth katalógusában")
        self.search = QPushButton("Keresés")
        self.search.clicked.connect(self.find)
        self.query.returnPressed.connect(self.find)
        self.buttons(market, self.query, self.search)
        self.only_version = QCheckBox("Csak a kiválasztott Minecraft-verzióhoz")
        self.only_version.toggled.connect(self.find)
        market.addWidget(self.only_version)
        market.addWidget(self.hits)
        self.download = QPushButton("Letöltés és bekapcsolás")
        self.download.setObjectName("play")
        self.download.clicked.connect(self.install)
        market.addWidget(self.download)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        self.library.currentRowChanged.connect(self.controls)
        self.hits.currentRowChanged.connect(self.controls)
        self.tabs.currentChanged.connect(self.load_if_visible)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.load_if_visible)

    def load_if_visible(self):
        if (self.needs_search and self.context and self.isVisible() and self.isEnabled()
                and self.tabs.currentIndex() == 0 and self.task is None):
            self.find()

    @staticmethod
    def buttons(layout, *widgets):
        row = QHBoxLayout()
        for widget in widgets:
            row.addWidget(widget)
        layout.addLayout(row)

    def bind(self, game, name, version, loader):
        if self.context == (game, version, loader):
            return
        self.context = (game, version, loader)
        self.store = Store(game, version, loader) if game and version else None
        self.scope.setText(f"{name}   /   Minecraft {version}   /   {loader.title()}" if self.store
                           else f"{loader.title()} • Böngészés. Telepítéshez válassz profilt és verziót a Játék lapon.")
        self.needs_search = True
        self.hits.clear()
        self.message.setText("A bekapcsolt modok a következő indításkor töltődnek be.")
        self.refresh()

    def refresh(self):
        try:
            self.rows = self.store.items() if self.store else {}
        except (OSError, ValueError) as exc:
            self.rows = {}
            self.store = None
            self.message.setText(str(exc))
        self.library.clear()
        for key, row in sorted(self.rows.items(), key=lambda pair: pair[1]["name"].casefold()):
            state = "Bekapcsolva" if row["enabled"] else "Kikapcsolva"
            self.item(self.library, f"{row['name']}   ·   {row['version']}   ·   {state}", key)
        if not self.rows:
            item = QListWidgetItem("Még nincs telepített mod.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.library.addItem(item)
        self.controls()

    @staticmethod
    def item(widget, title, key):
        item = QListWidgetItem(title)
        item.setData(Qt.ItemDataRole.UserRole, key)
        widget.addItem(item)
        return item

    @staticmethod
    def key(widget):
        item = widget.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def controls(self):
        idle = self.allow_changes and self.store is not None and self.task is None
        row = self.rows.get(self.key(self.library))
        self.toggle.setText("Kikapcsolás" if row and row["enabled"] else "Bekapcsolás")
        self.importer.setEnabled(idle)
        self.query.setEnabled(self.task is None)
        self.search.setEnabled(self.task is None)
        self.only_version.setEnabled(bool(self.context and self.context[1] and self.task is None))
        for widget in (self.toggle, self.delete):
            widget.setEnabled(bool(idle and row))
        key = self.key(self.hits)
        item = self.hits.currentItem()
        versions = item.data(Qt.ItemDataRole.UserRole + 1) if item else None
        compatible = not versions or (self.store and self.store.version in versions)
        self.download.setEnabled(bool(idle and key and key not in self.rows and compatible))
        self.download.setToolTip("" if compatible else "A kiválasztott Minecraft-verzióhoz nincs kiadás.")

    def run(self, action, status, complete):
        if self.task:
            return
        self.task = Task(action)
        self.message.setText(status)
        context = self.context
        self.task.result.connect(lambda value: complete(value) if context == self.context else None)
        self.task.error.connect(lambda message: self.message.setText(message) if context == self.context else None)
        self.task.finished.connect(self.finished)
        self.busyChanged.emit()
        self.controls()
        self.task.start()

    def finished(self):
        self.task.deleteLater()
        self.task = None
        self.refresh()
        self.busyChanged.emit()

    def find(self):
        if not self.context or self.task or not self.isEnabled():
            return
        self.needs_search = False
        _, selected, loader = self.context
        version = selected if self.only_version.isChecked() else None
        query = self.query.text().strip()
        def action():
            with requests.Session() as session:
                return Market(session).search(version, query, loader)
        self.hits.clear()
        self.run(action, "Modok betöltése a Modrinthről…", self.found)

    def found(self, hits):
        for hit in hits:
            item = self.item(self.hits, "   ·   ".join(filter(None, (hit["title"], hit.get("author")))), hit["project_id"])
            item.setToolTip(hit.get("description") or "")
            item.setData(Qt.ItemDataRole.UserRole + 1, hit.get("versions") or [])
        if hits:
            self.hits.setCurrentRow(0)
        self.message.setText(f"{len(hits)} találat." if hits else "Nincs találat. Próbálj másik nevet vagy módosítsd a verziószűrőt.")

    def install(self):
        key, store = self.key(self.hits), self.store
        if not key or not store:
            return
        def action():
            with requests.Session() as session:
                Market(session).install(store, key)
        self.run(action, "Mod és függőségeinek letöltése…",
                 lambda _: self.message.setText("Sikeres telepítés. A mod be van kapcsolva."))

    def import_file(self):
        name, _ = QFileDialog.getOpenFileName(self, f"{self.store.loader.title()}-mod importálása", "", "Mod (*.jar)")
        if name:
            store = self.store
            self.run(lambda: store.local(Path(name)), "Importálás…",
                     lambda _: self.message.setText("Importálva. A helyi JAR függőségeit külön add hozzá."))

    def modify(self, remove):
        key = self.key(self.library)
        if not key:
            return
        if remove and QMessageBox.question(self, "Mod eltávolítása",
                f"Eltávolítod ezt a modot? {self.rows[key]['name']}") != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.change(key, remove)
            self.message.setText("A modlista frissült.")
            self.refresh()
        except (ValueError, OSError) as exc:
            self.message.setText(str(exc))
