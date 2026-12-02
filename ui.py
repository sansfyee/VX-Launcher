"""Magyar nyelvű asztali felület."""

from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QPointF, QSize, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPixmap,
    QPolygonF,
    QTextCursor,
)
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QButtonGroup,
    QFrame,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QAbstractItemView,
)

from themes import THEMES, SIGILS, stylesheet
from vx_panel import VXPanel
from version import VERSION
from mc_manager import Catalog, Game, ram_limit
from mod_panel import ModPanel
from skin_manager import normalize, preview

STYLE = """
QWidget {color:#f4f0f1; font:14px 'Segoe UI','DejaVu Sans'; selection-background-color:#326856;}
QMainWindow, QDialog, QMessageBox, QWidget#shell {background:#10191e;}
QFrame#rail {background:#142126; border-right:1px solid #304349;}
QLabel#brand {font-size:21px;font-weight:700;color:#fff4f5;padding:2px 8px;}
QLabel#heading {font-size:27px;font-weight:700;}
QLabel#heroTitle {font-size:34px;font-weight:700;color:#fff;}
QLabel#edition {font-size:12px;font-weight:600;color:#a8e5d7;}
QLabel#section {font-weight:600;} QLabel#notice, QLabel#muted {color:#c5bfc2;}
QFrame#card,QLabel#portrait {background:#1a292f;border:1px solid #32454c;border-radius:10px;}
QPushButton,QComboBox,QLineEdit,QSpinBox {background:#23363c;border:1px solid #435b61;
 border-radius:6px;padding:7px 10px;min-height:18px;}
QPushButton:hover,QComboBox:hover {background:#30434a;border-color:#647e7d;}
QPushButton:focus,QComboBox:focus,QLineEdit:focus,QSpinBox:focus,QSlider:focus {border:1px solid #68d9bc;}
QPushButton:disabled,QComboBox:disabled {background:#201f21;color:#999195;border-color:#32454c;}
QPushButton#play {background:#137359;border:1px solid #368e73;color:white;font-weight:700;padding:10px;}
QPushButton#play:hover {background:#1b8367;} QPushButton#play:disabled {background:#23362f;color:#abbdb6;border-color:#344b40;}
QPushButton#nav {text-align:left;padding:10px 12px;min-height:22px;background:transparent;
 border:1px solid transparent;border-left:3px solid transparent;border-radius:8px;color:#d0c7cd;}
QPushButton#nav:hover {background:#24363b;color:#fff;}
QPushButton#nav:checked {background:#25453e;border-left-color:#67d9b5;color:#fff;font-weight:600;}
QPushButton#nav:pressed {background:#345c50;}
QPushButton#nav:focus {border-color:#8ae4c9;}
QPushButton#play:focus {border:1px solid #8ae4c9;}
QComboBox QAbstractItemView,QPlainTextEdit,QTableWidget {background:#172328;border:1px solid #403b40;selection-background-color:#2f6556;}
QPlainTextEdit {font:13px monospace;padding:9px;} QHeaderView::section,QTableCornerButton::section {background:#25343a;color:#e4dde0;border:0;padding:8px;}
QTableWidget {gridline-color:#343035;} QProgressBar {background:#252326;border:0;border-radius:4px;text-align:center;color:white;}
QProgressBar::chunk {background:#33846c;border-radius:4px;}
QSlider::groove:horizontal {height:5px;background:#3b363a;border-radius:2px;}
QSlider::sub-page:horizontal {background:#459d81;} QSlider::handle:horizontal {background:#72dcb9;width:14px;margin:-5px 0;border-radius:7px;}
QTabWidget::pane {border:1px solid #394950;border-radius:8px;background:#192429;}
QTabBar::tab {padding:10px 16px;color:#b4c6ca;background:#192429;}
QTabBar::tab:selected {color:white;border-bottom:2px solid #56d5b2;}
QListWidget {background:#131e23;border:0;border-radius:6px;outline:none;}
QListWidget::item {padding:10px;border-bottom:1px solid #2a393e;}
QListWidget::item:selected {background:#285248;color:#fff;}
QLabel#crash {color:#ff97a4;font-weight:bold;}
"""


def label(text, style):
    widget = QLabel(text)
    widget.setObjectName(style)
    return widget


def pixel_icon(pattern, color, scale=3):
    pix = QPixmap(len(pattern[0]) * scale, len(pattern) * scale)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    for y, line in enumerate(pattern):
        for x, bit in enumerate(line):
            if bit == "1":
                painter.fillRect(x * scale, y * scale, scale, scale, QColor(color))
    painter.end()
    return QIcon(pix)


ICONS = {
    "Teljesítmények": ("0111110","1101011","1101011","0111110","0011100","0001000","0111110"),
    "Jutalmak": ("0100010","0010100","1111111","1001001","1111111","1001001","1111111"),
    "Profil": ("0011100","0111110","0111110","0011100","0000000","0111110","1111111"),
    "Modok": ("0011100","0111110","1100011","1011101","1001001","0101010","0011100"),
    "Játék": (
        "0100000",
        "0110000",
        "0111000",
        "0111100",
        "0111000",
        "0110000",
        "0100000",
    ),
    "Skin": (
        "0111110",
        "0100010",
        "0111110",
        "0001000",
        "0111110",
        "1101011",
        "0100010",
    ),
    "Játékidő": (
        "0011100",
        "0100010",
        "1001001",
        "1001101",
        "1000001",
        "0100010",
        "0011100",
    ),
    "Beállítások": (
        "0010000",
        "1111111",
        "0010000",
        "0000000",
        "0000100",
        "1111111",
        "0000100",
    ),
    "Napló": (
        "1111111",
        "1000001",
        "1101001",
        "1010011",
        "1100001",
        "1001101",
        "1111111",
    ),
}


class GameBanner(QFrame):
    def __init__(self):
        super().__init__()
        self.theme = None
        self.setFixedHeight(124)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 12, 0, 12)
        layout.setSpacing(1)
        layout.addStretch()
        layout.addWidget(label("JAVA EDITION", "edition"))
        layout.addWidget(label("Minecraft", "heroTitle"))
        layout.addStretch()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        gradient = QLinearGradient(0, 0, self.width(), self.height())
        colors = THEMES.get(self.theme)
        gradient.setColorAt(0, QColor(colors[5] if colors else "#172d35"))
        gradient.setColorAt(1, QColor(colors[4] if colors else "#205d53"))
        painter.setBrush(gradient)
        painter.drawRoundedRect(self.rect().toRectF(), 10, 10)
        if self.theme in SIGILS:
            # A minták kizárólag a fejléc jobb oldalán rajzolódnak ki.
            right = self.width()
            if self.theme == "nether":
                for offset, height in ((222, 21), (210, 34), (172, 14), (48, 26), (31, 40)):
                    painter.fillRect(right-offset, 115-height, 12, height, QColor("#44262e"))
                for x, y in ((207, 48), (181, 73), (150, 39), (48, 55), (35, 29)):
                    painter.fillRect(right-x, y, 3, 5, QColor("#ff965b"))
                inks = {"s": "#392d42", "a": "#aa55ca", "b": "#72328f", "c": "#de92ee"}
            else:
                for x, y in ((220, 36), (195, 72), (162, 28), (57, 57), (29, 34)):
                    painter.fillRect(right-x, y, 3, 3, QColor("#d8c0eb"))
                inks = {"s": "#544360", "a": "#dbd4a2", "b": "#9e87bc", "c": "#e6b9ff"}
            for y, line in enumerate(SIGILS[self.theme]):
                for x, pixel in enumerate(line):
                    if pixel in inks:
                        painter.fillRect(right-150 + 6*x, 22 + 6*y, 6, 6, QColor(inks[pixel]))
            painter.end()
            return
        # Izometrikus blokkok, a jobb szélhez igazítva.
        for col, level in ((-1, 0), (0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (1, 2)):
            x, y = self.width() - 103 + col * 28, 89 + col * 5 - level * 24
            light, middle, dark = colors[2:5] if colors else ("#72ddb8", "#3c9c85", "#287564")
            for color, pts in (
                (light, [(0, -12), (24, 0), (0, 12), (-24, 0)]),
                (middle, [(-24, 0), (0, 12), (0, 34), (-24, 22)]),
                (dark, [(0, 12), (24, 0), (24, 22), (0, 34)]),
            ):
                painter.setBrush(QColor(color))
                painter.drawPolygon(
                    QPolygonF([QPointF(x + dx, y + dy) for dx, dy in pts])
                )
        painter.end()


def card(parent):
    frame = QFrame()
    frame.setObjectName("card")
    panel = QVBoxLayout(frame)
    panel.setContentsMargins(16, 13, 16, 13)
    panel.setSpacing(8)
    parent.addWidget(frame)
    return panel


def row(*widgets):
    bar = QHBoxLayout()
    for widget in widgets:
        bar.addWidget(widget)
    return bar


def button(label, slot):
    widget = QPushButton(label)
    widget.clicked.connect(slot)
    return widget


def int_pref(prefs, key, default):
    try:
        return int(prefs.get(key, default))
    except (ValueError, TypeError):
        return default


def duration(ns):
    hours, rem = divmod(ns // 1_000_000_000, 3600)
    minutes, seconds = divmod(rem, 60)
    return f"{hours}:{minutes:02}:{seconds:02}"


class Window(QMainWindow):
    def __init__(self, root, db):
        super().__init__()
        self.root, self.db = root, db
        self.catalog = self.worker = None
        self.entries, self.online = {}, False
        self.prefs = db.settings()
        self.preferred_version = self.prefs.get("version")
        self.setWindowTitle(f"VX Launcher v{VERSION} · Minecraft Java Edition")
        self.setWindowIcon(QIcon(str(Path(__file__).with_name("logo.ico"))))
        self.resize(980, 660)
        wrapper = QWidget()
        wrapper.setObjectName("shell")
        self.setCentralWidget(wrapper)
        shell = QHBoxLayout(wrapper)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("rail")
        sidebar.setMinimumWidth(188)
        self.rail = QVBoxLayout(sidebar)
        self.rail.setContentsMargins(12, 24, 12, 20)
        self.rail.setSpacing(6)
        self.rail.addWidget(label("VX Launcher", "brand"))
        self.rail.addSpacing(20)
        shell.addWidget(sidebar)
        outer = QVBoxLayout()
        outer.setContentsMargins(22, 20, 22, 14)
        outer.setSpacing(12)
        shell.addLayout(outer, 1)
        self.heading = label("Játék", "heading")
        outer.addWidget(self.heading)
        self.tabs = QStackedWidget()
        self.navigation = QButtonGroup(self)
        self.navigation.idClicked.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.sync_menu)
        outer.addWidget(self.tabs, 1)
        game = self.page("Játék")
        self.banner = GameBanner()
        game.addWidget(self.banner)
        profile_card = card(game)
        self.profiles = QComboBox()
        self.add = button("Új profil", self.new_profile)
        self.remove = button("Profil törlése", self.remove_profile)
        profile_card.addWidget(label("Offline profil", "section"))
        profile_row = row(self.profiles, self.add, self.remove)
        profile_row.setStretch(0, 1)
        profile_card.addLayout(profile_row)
        self.filter = QComboBox()
        for caption, value in (
            ("Minden verzió", "all"),
            ("Release", "release"),
            ("Snapshot", "snapshot"),
            ("Old • alpha / beta", "old"),
            ("Telepítve", "local"),
        ):
            self.filter.addItem(caption, value)
        self.versions = QComboBox()
        self.refresh = button("Lista frissítése", self.refresh_catalog)
        version_card = card(game)
        version_card.addWidget(label("Játékverzió", "section"))
        version_row = row(self.filter, self.versions, self.refresh)
        version_row.setStretch(1, 1)
        version_card.addLayout(version_row)
        self.loader = QComboBox()
        self.loader.addItem("Fabric (modok nélkül vanilla)", "fabric")
        self.loader.addItem("Forge", "forge")
        self.loader.setCurrentIndex(max(0, self.loader.findData(self.prefs.get("loader", "fabric"))))
        version_card.addLayout(row(QLabel("Modbetöltő"), self.loader))
        self.catalog_state = QLabel()
        self.catalog_state.setWordWrap(True)
        self.catalog_state.setObjectName("muted")
        version_card.addWidget(self.catalog_state)
        game.addStretch()
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.play = button("Játék indítása", lambda: self.start(True))
        self.install = button("Telepítés / javítás", lambda: self.start(False))
        self.play.setObjectName("play")
        game.addWidget(self.progress)
        game.addLayout(row(self.install, self.play))

        mods = self.page("Modok")
        self.mods = ModPanel()
        mods.addWidget(self.mods)
        self.mods.busyChanged.connect(self.update_buttons)

        skin = self.page("Skin")
        self.portrait = label("", "portrait")
        self.portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
        skin.addWidget(self.portrait, 1)
        self.model = QComboBox()
        self.model.addItems(["default", "slim"])
        self.skin_file = button("PNG kiválasztása", self.choose_skin)
        self.clear_skin = button("Skin eltávolítása", lambda: self.save_skin(None))
        skin.addLayout(
            row(QLabel("PNG karmodellje"), self.model, self.skin_file, self.clear_skin)
        )
        note = QLabel(
            "A csomag indításkor aktiválódik. A textúrát mindkét karformára "
            "illesztjük. A játékbeli karmodellt a profil létrehozásakor választod ki."
        )
        note.setWordWrap(True)
        skin.addWidget(note)

        stats = self.page("Játékidő")
        self.total = QLabel()
        stats.addWidget(self.total)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Verzió", "Játékidő", "Utolsó indítás"])
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        stats.addWidget(self.table)

        self.vx = VXPanel(self)
        self.rail.addStretch()
        settings = self.page("Beállítások")
        form = QFormLayout()
        settings.addLayout(form)
        self.ram = QSlider(Qt.Orientation.Horizontal)
        self.ram.setRange(1, ram_limit() // 256)
        self.ram.setValue(int_pref(self.prefs, "ram", min(4096, ram_limit())) // 256)
        self.ram_label = QLabel()
        self.ram.valueChanged.connect(self.show_ram)
        self.show_ram()
        form.addRow("Játék memóriája", row(self.ram, self.ram_label))
        self.java = QLineEdit(self.prefs.get("java", ""))
        self.java.setPlaceholderText(
            "Automatikus • telepített runtime, JAVA_HOME, PATH"
        )
        form.addRow(
            "Java futtató", row(self.java, button("Tallózás", self.choose_java))
        )
        self.width_box, self.height_box = QSpinBox(), QSpinBox()
        for box, key, default, minimum in (
            (self.width_box, "width", 1280, 320),
            (self.height_box, "height", 720, 240),
        ):
            box.setRange(minimum, 16384)
            box.setValue(int_pref(self.prefs, key, default))
        form.addRow("Ablakméret", row(self.width_box, QLabel("×"), self.height_box))
        self.behavior = QComboBox()
        self.behavior.addItems(
            ["Maradjon látható", "Kis méret", "Elrejtés a játék végéig"]
        )
        self.behavior.setCurrentIndex(max(0, min(2, int_pref(self.prefs, "behavior", 0))))
        form.addRow("Játék közben", self.behavior)
        settings.addWidget(button("Beállítások mentése", self.save_settings))
        settings.addStretch()

        logs = self.page("Napló")
        self.log_page = logs.parentWidget()
        self.reason = QLabel()
        self.reason.setWordWrap(True)
        self.reason.setObjectName("crash")
        logs.addWidget(self.reason)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(4000)
        logs.addWidget(self.console)
        logs.addWidget(
            button(
                "Látható napló másolása",
                lambda: QApplication.clipboard().setText(self.console.toPlainText()),
            )
        )
        self.notice = QLabel("")
        self.notice.setObjectName("notice")
        self.notice.setWordWrap(True)
        outer.addWidget(self.notice)
        self.profiles.currentIndexChanged.connect(self.profile_changed)
        self.model.currentTextChanged.connect(self.change_model)
        self.loader.currentIndexChanged.connect(self.update_buttons)
        self.versions.currentIndexChanged.connect(self.update_buttons)
        self.versions.activated.connect(self.version_selected)
        self.filter.currentIndexChanged.connect(self.filter_versions)
        self.reload_profiles(self.prefs.get("profile"))
        self.refresh_catalog()

    def page(self, name):
        widget = QWidget()
        index = self.tabs.count()
        nav = QPushButton("  " + name)
        nav.setAccessibleName(name)
        nav.setObjectName("nav")
        nav.setCheckable(True)
        nav.setCursor(Qt.CursorShape.PointingHandCursor)
        nav.setIcon(pixel_icon(ICONS[name], "#81d8c2"))
        nav.setIconSize(QSize(21, 21))
        self.navigation.addButton(nav, index)
        self.rail.addWidget(nav)
        self.tabs.addWidget(widget)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        return layout

    def apply_theme(self, theme):
        if self.banner.theme == theme:
            return
        self.banner.theme = theme
        self.banner.update()
        QApplication.instance().setStyleSheet(stylesheet(STYLE, theme))
        accent = THEMES[theme][1] if theme in THEMES else "#81d8c2"
        for nav in self.navigation.buttons():
            nav.setIcon(pixel_icon(ICONS[nav.accessibleName()], accent))

    def sync_menu(self, index):
        nav = self.navigation.button(index)
        if hasattr(self, "vx"):
            self.vx.update_bridge()
        nav.setChecked(True)
        self.heading.setText(nav.accessibleName())

    def show_ram(self):
        value = self.ram.value() * 256
        self.ram_label.setText(f"{min(512, value)} – {value} MiB")

    def save_settings(self):
        self.db.save(
            loader=self.loader.currentData(),
            java=self.java.text().strip(),
            ram=self.ram.value() * 256,
            width=self.width_box.value(),
            height=self.height_box.value(),
            behavior=self.behavior.currentIndex(),
        )
        self.prefs = self.db.settings()
        self.notice.setText("Beállítások mentve.")

    def choose_java(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Válaszd a java vagy java.exe futtatót"
        )
        if path:
            self.java.setText(path)

    def reload_profiles(self, active):
        self.profiles.blockSignals(True)
        self.profiles.clear()
        for item in self.db.profiles():
            self.profiles.addItem(item["name"], item)
            if item["id"] == active:
                self.profiles.setCurrentIndex(self.profiles.count() - 1)
        self.profiles.blockSignals(False)
        self.profile_changed()

    def profile_changed(self):
        p = self.profiles.currentData()
        if self.worker is None:
            self.notice.setText("" if p else "A Játék lapon hozz létre egy profilt.")
        if p:
            self.db.save(profile=p["id"])
            self.model.blockSignals(True)
            self.model.setCurrentText(p["model"])
            self.model.blockSignals(False)
        if p and p["skin"]:
            try:
                self.portrait.setPixmap(preview(p["skin"], p["model"]))
            except (OSError, ValueError, TypeError):
                self.portrait.setText("A tárolt skin sérült. Válassz új PNG-fájlt.")
        else:
            self.portrait.setText("Nincs kiválasztott skin.")
        self.refresh_stats()
        self.vx.changed()
        self.update_buttons()

    def new_profile(self):
        name, ok = QInputDialog.getText(self, "Új profil", "Játékosnév (3–16 karakter)")
        if ok:
            model, ok = QInputDialog.getItem(
                self,
                "Profil karmodellje",
                "Játékbeli karmodell (a profil UUID-jéhez tartozik)",
                ["default", "slim"],
                0,
                False,
            )
            if ok:
                self.reload_profiles(self.db.create(name, model))

    def remove_profile(self):
        p = self.profiles.currentData()
        if (
            QMessageBox.question(
                self,
                "Profil törlése",
                f"Törlöd {p['name']} profilját, skinjét, játékidejét és VX-haladását? A világmentések megmaradnak.",
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.db.delete(p["id"])
            self.reload_profiles(None)

    def choose_skin(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Offline skin", filter="PNG (*.png *.PNG)"
        )
        if path:
            self.save_skin(normalize(Path(path)))

    def change_model(self):
        if p := self.profiles.currentData():
            self.save_skin(p["skin"])

    def save_skin(self, data):
        p = self.profiles.currentData()
        if not p:
            return
        self.db.skin(p["id"], data, self.model.currentText())
        self.reload_profiles(p["id"])

    def refresh_stats(self):
        p = self.profiles.currentData()
        rows = self.db.stats(p["id"]) if p else []
        self.total.setText(f"Összes játékidő • {duration(sum(r[1] for r in rows))}")
        self.table.setRowCount(len(rows))
        for i, (version, ns, started) in enumerate(rows):
            date = (
                datetime.fromisoformat(started)
                .astimezone()
                .strftime("%Y-%m-%d %H:%M:%S")
            )
            for j, text in enumerate((version, duration(ns), date)):
                self.table.setItem(i, j, QTableWidgetItem(text))

    def refresh_catalog(self):
        if self.catalog or self.worker or self.mods.task:
            return
        self.catalog = Catalog(self.root)
        self.catalog.result.connect(self.set_catalog)
        self.catalog.status.connect(self.catalog_state.setText)
        self.catalog.error.connect(self.catalog_state.setText)
        self.catalog.finished.connect(self.catalog_done)
        self.catalog_state.setText("Mojang verziólista lekérése…")
        self.update_buttons()
        self.catalog.start()

    def catalog_done(self):
        self.catalog.deleteLater()
        self.catalog = None
        self.update_buttons()

    def set_catalog(self, entries, online):
        self.entries, self.online = entries, online
        self.filter_versions()

    def version_selected(self, index):
        self.preferred_version = self.versions.itemData(index)
        if self.preferred_version:
            self.db.save(version=self.preferred_version)

    def filter_versions(self):
        previous = self.versions.currentData()
        category = self.filter.currentData()
        self.versions.blockSignals(True)
        self.versions.clear()
        for key, item in self.entries.items():
            kind = item["type"]
            if (
                category in ("all", kind)
                or (category == "old" and kind.startswith("old"))
                or (category == "local" and item["local"])
            ):
                self.versions.addItem(key + (" • helyi" if item["local"] else ""), key)
        index = self.versions.findData(self.preferred_version)
        if index < 0:
            index = self.versions.findData(previous)
        if index >= 0:
            self.versions.setCurrentIndex(index)
        self.versions.blockSignals(False)
        self.update_buttons()

    def update_buttons(self):
        idle = self.worker is None and self.catalog is None and self.mods.task is None
        p = self.profiles.currentData()
        ready = bool(idle and p and self.versions.currentData())
        self.mods.setEnabled(self.worker is None)
        self.mods.allow_changes = self.catalog is None
        self.mods.bind(self.root / "profiles" / p["id"] if p else None, p["name"] if p else "", self.versions.currentData(), self.loader.currentData())
        self.mods.controls()
        self.vx.update_bridge()
        if self.worker is None and self.mods.needs_search and self.mods.isVisible():
            QTimer.singleShot(0, self.mods.load_if_visible)
        self.play.setEnabled(ready)
        self.install.setEnabled(ready and self.online)
        self.refresh.setEnabled(idle and self.catalog is None)
        for w in (self.profiles, self.add, self.versions, self.filter, self.loader):
            w.setEnabled(idle)
        for w in (self.remove, self.model, self.skin_file, self.clear_skin):
            w.setEnabled(idle and p is not None)

    def start(self, launch):
        if self.worker or self.catalog or self.mods.task:
            return
        if not self.profiles.currentData() or self.versions.currentData() not in self.entries:
            return
        if not launch and not self.online:
            return
        self.save_settings()
        version = self.versions.currentData()
        self.db.save(version=version)
        self.prefs["version"] = self.preferred_version = version
        self.console.clear()
        self.reason.clear()
        self.diagnoses = set()
        self.log_tail = ""
        self.worker = Game(
            self.root,
            self.db,
            self.entries[version],
            self.profiles.currentData(),
            dict(self.prefs),
            self.online,
            launch,
            scanner=self.vx.scanner,
        )
        self.worker.log.connect(self.append_log)
        self.worker.status.connect(self.notice.setText)
        self.worker.error.connect(self.failure)
        self.worker.progress.connect(self.set_progress)
        self.worker.playing.connect(self.playing)
        self.worker.installed.connect(self.installed)
        self.worker.ended.connect(self.ended)
        self.worker.finished.connect(self.done)
        self.update_buttons()
        self.progress.setRange(0, 0)
        self.worker.start()

    def installed(self, version):
        if version in self.entries:
            self.entries[version]["local"] = True
            self.filter_versions()

    def set_progress(self, value, maximum):
        self.progress.setRange(0, max(1, maximum))
        self.progress.setValue(value)

    def append_log(self, text):
        sample = (self.log_tail + text).lower()
        for patterns, hint in (
            (
                ("outofmemoryerror", "could not reserve enough space"),
                "Memóriahiba. Ellenőrizd a RAM-keretet.",
            ),
            (
                ("unsupportedclassversionerror", "unrecognized vm option", "jni error"),
                "Ellenőrizd a Java-verziót.",
            ),
            (
                (
                    "noclassdeffounderror",
                    "classnotfoundexception",
                    "unsatisfiedlinkerror",
                ),
                "Hiányzó Java- vagy natív függőség. Futtasd a telepítés / javítás műveletet.",
            ),
        ):
            if any(p in sample for p in patterns):
                self.diagnoses.add(hint)
        self.log_tail = sample[-80:]
        cursor = self.console.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.console.setTextCursor(cursor)

    def playing(self):
        self.vx.timer.start()
        self.vx.sync()
        self.notice.setText("A Minecraft fut.")
        self.refresh_stats()
        behavior = int(self.worker.settings["behavior"])
        if behavior == 1:
            self.showMinimized()
        elif behavior == 2:
            self.hide()

    def ended(self, code):
        self.showNormal()
        if code:
            self.failure(
                f"A Minecraft leállt. Kilépési kód: {code}. "
                + " ".join(sorted(self.diagnoses))
            )
        else:
            self.notice.setText("A játék véget ért.")

    def failure(self, message):
        self.showNormal()
        self.notice.setText("Hiba történt. A részletek a Napló lapon olvashatók.")
        self.reason.setText(message)
        self.append_log("\n" + message + "\n")
        self.tabs.setCurrentWidget(self.log_page)

    def done(self):
        self.vx.sync()
        self.vx.timer.stop()
        self.worker.deleteLater()
        self.worker = None
        if self.progress.maximum() == 0:
            self.progress.setRange(0, 100)
        self.update_buttons()
        self.refresh_stats()

    def closeEvent(self, event):
        if self.worker or self.catalog or self.mods.task or self.vx.task:
            self.notice.setText(
                "Bezárás előtt várd meg a művelet végét, vagy lépj ki a játékból."
            )
            event.ignore()
        else:
            event.accept()
