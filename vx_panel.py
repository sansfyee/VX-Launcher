"""A VX-teljesítmények, jutalmak és profil megjelenítése."""
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QPixmap
from wallpapers import WALLPAPERS, image_path, export
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QProgressBar, QPushButton, QTableWidget,
    QTableWidgetItem, QGridLayout, QSystemTrayIcon, QTabWidget, QVBoxLayout, QWidget, QMessageBox)

from achievements import REWARDS, Scanner, equip, rank, snapshot
from mod_panel import Task


def action(layout, title, callback):
    btn = QPushButton(title)
    btn.clicked.connect(callback)
    layout.addWidget(btn)
    return btn


class VXPanel:
    def __init__(self, window):
        self.window, self.db = window, window.db
        self.scanner = Scanner(window.root, self.db)
        self.task = None
        self.tray = QSystemTrayIcon(window.windowIcon(), window)
        self.popup = QLabel(None, Qt.WindowType.ToolTip | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.popup.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.popup.setTextFormat(Qt.TextFormat.PlainText)
        self.popup.setStyleSheet("background:#172328;color:white;border:1px solid #67d9b5;padding:12px;")
        self.hide_popup = QTimer(window)
        self.hide_popup.setSingleShot(True)
        self.hide_popup.timeout.connect(self.popup.hide)
        self.pending = False
        self.force_pending = False
        self.live_pending = None
        self.state = None
        self.rows = []
        self.timer = QTimer(window)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self.sync)

        page = window.page("Teljesítmények")
        self.summary = QLabel()
        page.addWidget(self.summary)
        filters = QHBoxLayout()
        page.addLayout(filters)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Keresés név vagy azonosító szerint")
        filters.addWidget(self.search, 1)
        self.category = QComboBox()
        self.category.addItems(["Alapjáték", "Modok és adatcsomagok"])
        filters.addWidget(self.category)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Teljesítmény", "Állapot", "VX XP"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        page.addWidget(self.table)
        self.search.textChanged.connect(self.render_rows)
        self.category.currentIndexChanged.connect(self.render_rows)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        page.addWidget(self.message)
        action(page, "Mentések szinkronizálása", lambda: self.sync(True))
        self.bridge = QLabel()
        page.addWidget(self.bridge)
        self.install = action(page, "VX Achievement Bridge telepítése", self.install_bridge)

        rewards = window.page("Jutalmak")
        self.reward_xp = QLabel()
        rewards.addWidget(self.reward_xp)
        self.buttons = {}
        sections = QTabWidget()
        rewards.addWidget(sections)
        gallery = QWidget()
        sections.addTab(gallery, "Asztali háttérképek")
        wall = QVBoxLayout(gallery)
        self.wall_list = QComboBox()
        for key, (title, threshold) in WALLPAPERS.items():
            self.wall_list.addItem(f"{title} · {threshold} VX XP", key)
        wall.addWidget(self.wall_list)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        wall.addWidget(self.preview, 1)
        self.save_wall = action(wall, "", self.save_wallpaper)
        self.wall_list.currentIndexChanged.connect(self.render_wallpaper)
        cosmetics = QWidget()
        sections.addTab(cosmetics, "Profil és témák")
        grid = QGridLayout(cosmetics)
        for index, key in enumerate(sorted(REWARDS, key=lambda k: REWARDS[k][2])):
            btn = QPushButton()
            btn.setMinimumHeight(60)
            btn.clicked.connect(lambda _, k=key: self.toggle(k))
            grid.addWidget(btn, index // 2, index % 2)
            self.buttons[key] = btn
        grid.setRowStretch((len(REWARDS) + 1) // 2, 1)

        profile = window.page("Profil")
        self.badge = QLabel()
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setTextFormat(Qt.TextFormat.PlainText)
        self.badge.setMinimumHeight(115)
        profile.addWidget(self.badge)
        self.level = QLabel()
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        profile.addWidget(self.level)
        profile.addWidget(self.bar)
        profile.addWidget(QLabel("További játékmappák ehhez a profilhoz"))
        self.folders = QComboBox()
        profile.addWidget(self.folders)
        controls = QHBoxLayout()
        profile.addLayout(controls)
        self.add = action(controls, "Mappa hozzáadása", self.add_folder)
        self.remove = action(controls, "Eltávolítás a listából", self.remove_folder)
        profile.addStretch()
        self.animation = QTimer(window)
        self.animation.setInterval(650)
        self.animation.timeout.connect(self.animate)
        self.phase = False

    def profile(self):
        return (self.window.profiles.currentData() or {}).get("id")

    def changed(self):
        self.message.clear()
        self.refresh_folders()
        self.render()
        self.sync(True)

    def refresh_folders(self):
        identity = self.profile()
        self.folders.clear()
        with self.db.connect() as db:
            for path, in db.execute("SELECT path FROM vx_folders WHERE profile=? ORDER BY path", (identity,)):
                self.folders.addItem(path)
        self.add.setEnabled(bool(identity))
        self.remove.setEnabled(bool(self.folders.count()))

    def add_folder(self):
        path = QFileDialog.getExistingDirectory(self.window, "Válaszd a saves mappát tartalmazó játékmappát")
        if path:
            with self.db.connect() as db:
                db.execute("INSERT OR IGNORE INTO vx_folders VALUES(?,?)", (self.profile(), path))
            self.refresh_folders()
            self.sync(True)

    def remove_folder(self):
        with self.db.connect() as db:
            db.execute("DELETE FROM vx_folders WHERE profile=? AND path=?", (self.profile(), self.folders.currentText()))
        self.refresh_folders()

    def sync(self, force=False, final_profile=None):
        identity = self.profile()
        if not identity:
            return
        live = identity == final_profile or (self.timer.isActive() and
                not getattr(self.window.worker, "native_toasts", False))
        if self.task:
            if live:
                self.live_pending = identity
            self.force_pending |= force
            self.pending = True
            return
        def scan():
            awards = []
            errors = self.scanner.scan(identity, force, awards if live and not force else None)
            return errors, awards
        self.task = Task(scan)
        self.task.result.connect(lambda result: self.synced(identity, result))
        self.task.error.connect(self.message.setText)
        self.task.finished.connect(self.finished)
        self.task.start()

    def synced(self, identity, result):
        errors, awards = result
        if identity == self.profile():
            self.message.setText("Újrapróbálható olvasási hiba: " + errors[0] if errors
                                 else "A helyi mentések szinkronizálva.")
            self.render()
            if awards:
                self.notify(awards)

    def notify(self, awards):
        title = "VX · Teljesítmény feloldva"
        name = awards[0][0] if len(awards) == 1 else f"{len(awards)} teljesítmény"
        body = f"{name}  ·  +{sum(points for _, points in awards)} VX XP"
        if QSystemTrayIcon.isSystemTrayAvailable() and QSystemTrayIcon.supportsMessages():
            self.tray.show()
            self.tray.showMessage(title, body, self.window.windowIcon(), 4200)
            return
        self.popup.setText(f"{title}\n{body}")
        self.popup.adjustSize()
        area = self.window.screen().availableGeometry()
        self.popup.move(area.right()-self.popup.width()-16, area.top()+16)
        self.popup.show()
        self.hide_popup.start(4200)

    def finished(self):
        self.task.deleteLater()
        self.task = None
        if self.pending:
            self.pending = False
            force = self.force_pending
            self.force_pending = False
            final_profile, self.live_pending = self.live_pending, None
            self.sync(force, final_profile)

    def update_bridge(self):
        mods = self.window.mods
        supported = self.window.versions.currentData() == "1.20.1" and self.window.loader.currentData() == "fabric"
        row = next((r for r in mods.rows.values() if "vx_achievement_bridge" in r["ids"]), {})
        enabled = supported and row.get("enabled")
        self.bridge.setText("Többjátékos szinkronizálás: a híd bekapcsolva (Fabric 1.20.1)."
                            if enabled else "Többjátékos szinkronizálás: inaktív.")
        upgrade = row.get("version") == "1.0.0" and "local-vx_achievement_bridge" in mods.rows
        self.install.setText("Híd frissítése · játékbeli értesítések" if upgrade else "VX Achievement Bridge telepítése")
        self.install.setVisible(bool(supported and mods.store and (not row or upgrade)))
        self.install.setEnabled(self.window.worker is None and mods.allow_changes and mods.task is None)

    def install_bridge(self):
        try:
            self.window.mods.store.local(Path(__file__).parent / "bridge/vx-achievement-bridge-1.20.1.jar",
                                         upgrade_bridge=True)
        except (ValueError, OSError) as exc:
            self.message.setText(str(exc))
            return
        self.window.mods.refresh()
        self.update_bridge()

    def render_wallpaper(self):
        key = self.wall_list.currentData()
        title, threshold = WALLPAPERS[key]
        photo = QPixmap(str(image_path(key)))
        self.preview.setPixmap(photo.scaledToWidth(420, Qt.TransformationMode.SmoothTransformation))
        self.preview.setAccessibleName(title)
        active = bool(self.profile())
        missing = max(0, threshold - self.xp)
        self.save_wall.setEnabled(active and not missing and not photo.isNull())
        self.save_wall.setText("Válassz profilt" if not active else
                               f"Még {missing} VX XP a feloldásig" if missing else
                               "A képfájl hiányzik" if photo.isNull() else "Háttérkép mentése…")

    def save_wallpaper(self):
        key = self.wall_list.currentData()
        identity = self.profile()
        path, _ = QFileDialog.getSaveFileName(self.window, "Háttérkép mentése",
                                              f"VX-{key}.jpg", "JPEG-kép (*.jpg)")
        if path:
            try:
                export(self.db, identity, key, Path(path))
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self.window, "Mentési hiba", str(exc))

    def toggle(self, key):
        if self.profile():
            equip(self.db, self.profile(), key)
            self.render()

    def animate(self):
        self.phase = not self.phase
        self.badge.setText(("✦ " if self.phase else "✧ ") + self.badge_name)

    def render(self):
        identity = self.profile()
        rows, xp, gear = snapshot(self.db, identity)
        name = (self.window.profiles.currentData() or {}).get("name", "Nincs kiválasztott profil")
        state = identity, name, rows, xp, gear
        if self.state == state:
            return
        self.state = state
        self.xp = xp
        self.render_wallpaper()
        self.rows = rows
        self.render_rows()
        vanilla = [r for r in rows if r[3] != "custom"]
        self.summary.setText(f"{sum(bool(r[6]) for r in vanilla)} / {len(vanilla)} alapjátékbeli teljesítmény")
        self.reward_xp.setText(f"{xp} VX XP • A feloldott jutalmak szabadon cserélhetők.")
        for key, (slot, title, threshold) in REWARDS.items():
            owned = gear.get(slot) == key
            status = "Levétel" if owned else "Alkalmazás" if xp >= threshold else f"Még {threshold-xp} XP"
            self.buttons[key].setText(f"{title}\n{slot} · {status}")
            self.buttons[key].setEnabled(bool(identity and xp >= threshold))
        self.badge_name = f"{name}\n{rank(xp)}" if identity else name
        if gear.get("Profilcím") in REWARDS:
            self.badge_name += "\n" + REWARDS[gear["Profilcím"]][1]
        self.badge.setText(self.badge_name)
        self.animation.stop()
        if gear.get("Animáció"):
            self.animate()
            self.animation.start()
        border = {"copper": "#dc905d", "amethyst": "#ce9eff"}.get(gear.get("Keret"), "#32454c")
        bg = {
            "sky": "qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #294f69,stop:0.55 #39725d,stop:1 #183745)",
            "sculk": "qradialgradient(cx:0.32,cy:0.62,radius:0.9,fx:0.32,fy:0.62,stop:0 #237a80,stop:0.3 #123e4d,stop:1 #080f24)"
        }.get(gear.get("Háttér"), "transparent")
        edge = "double" if gear.get("Keret") == "amethyst" else "solid"
        self.badge.setStyleSheet(f"background:{bg};border:4px {edge} {border};border-radius:10px;font-size:23px;")
        self.window.apply_theme(gear.get("Téma"))
        self.level.setText(f"{xp // 100 + 1}. szint   ·   {xp} VX XP   ·   Következő szint: {100-xp%100} XP")
        self.bar.setValue(xp % 100)

    def render_rows(self):
        text = self.search.text().casefold()
        custom = self.category.currentIndex() == 1
        rows = [r for r in self.rows if (r[3] == "custom") == custom and
                text in " ".join((r[0], r[1], r[7])).casefold()]
        self.table.setRowCount(len(rows))
        for index, (key, title, description, frame, hidden, xp, earned, original) in enumerate(rows):
            title_item = QTableWidgetItem(title or key)
            title_item.setToolTip("\n".join(filter(None, (key, description, "Rejtett kihívás" if hidden else ""))))
            self.table.setItem(index, 0, title_item)
            self.table.setItem(index, 1, QTableWidgetItem("Megszerezve" if earned else "Elérhető"))
            self.table.setItem(index, 2, QTableWidgetItem(str(xp)))
