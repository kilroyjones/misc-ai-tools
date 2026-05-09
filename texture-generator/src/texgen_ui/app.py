from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import qasync
from PySide6.QtCore import QProcess, QSettings, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from texgen_ui import fal_wrapper, gen, project as proj_mod
from texgen_ui.config import PromptEntry, PromptLibrary, default_library_path, load_library
from texgen_ui.project import HistoryEntry, Project, SetEntry

RECENT_LIMIT = 10


# ---------- Custom widgets ---------------------------------------------------


class SetItemWidget(QWidget):
    """One row in the right-pane set list: thumbnail + role input + remove button."""

    remove_requested = Signal(str)       # emits image_id
    role_changed = Signal(str, str)      # emits (image_id, new_role)

    THUMB_SIZE = 72

    def __init__(self, image_id: str, role: str, prompt_id: str, pixmap: QPixmap) -> None:
        super().__init__()
        self.image_id = image_id

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(8)

        thumb = QLabel()
        thumb.setFixedSize(self.THUMB_SIZE, self.THUMB_SIZE)
        if not pixmap.isNull():
            thumb.setPixmap(
                pixmap.scaled(
                    self.THUMB_SIZE, self.THUMB_SIZE,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        thumb.setStyleSheet("border: 1px solid #ccc; background: #f0f0f0;")
        layout.addWidget(thumb)

        right = QVBoxLayout()
        right.setSpacing(2)

        self.role_input = QLineEdit(role)
        self.role_input.setPlaceholderText("role (material ID)")
        self.role_input.editingFinished.connect(self._emit_role)
        right.addWidget(self.role_input)

        prompt_label = QLabel(prompt_id)
        prompt_label.setStyleSheet("color: #666; font-size: 10px;")
        right.addWidget(prompt_label)

        layout.addLayout(right, stretch=1)

        remove_btn = QPushButton("✕")
        remove_btn.setFixedSize(28, 28)
        remove_btn.setToolTip("Remove from set")
        remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.image_id))
        layout.addWidget(remove_btn)

    def _emit_role(self) -> None:
        self.role_changed.emit(self.image_id, self.role_input.text().strip())


# ---------- Main window ------------------------------------------------------


class MainWindow(QMainWindow):
    def __init__(self, library: PromptLibrary) -> None:
        super().__init__()
        self.setWindowTitle("Texture Generator")
        self.resize(1600, 1000)

        self.library = library
        self.project: Project | None = None
        self.in_flight = 0

        self._bake_process: QProcess | None = None
        self._settings = QSettings("remake-texture-editor", "texture-generator")

        self._build_menu()
        self._build_ui()
        self._update_bake_button()
        self._update_status("Open or create a project to get started.")
        self._try_load_last_project()

    # -- UI construction ---------------------------------------------------

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction("&New Project…", self.on_new_project)
        file_menu.addAction("&Open Project…", self.on_open_project)
        self._recent_menu = file_menu.addMenu("Open &Recent")
        file_menu.addSeparator()
        file_menu.addAction("E&xit", self.close)
        self._rebuild_recent_menu()

    def _build_ui(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_left_pane())
        splitter.addWidget(self._build_center_pane())
        splitter.addWidget(self._build_right_pane())
        splitter.setSizes([340, 900, 360])
        splitter.setChildrenCollapsible(False)
        self.setCentralWidget(splitter)

    def _build_left_pane(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        header = QLabel("PROMPTS")
        header.setStyleSheet("font-weight: 600; color: #444; letter-spacing: 0.08em;")
        layout.addWidget(header)

        hint = QLabel("Click to toggle. Multi-select is on — every selected prompt will be generated × batch count.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #888; font-size: 11px;")
        layout.addWidget(hint)

        self.prompt_list = QListWidget()
        self.prompt_list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.prompt_list.setAlternatingRowColors(True)
        self.prompt_list.setUniformItemSizes(True)
        self._populate_prompts()
        layout.addWidget(self.prompt_list, stretch=1)

        row = QHBoxLayout()
        clear_btn = QPushButton("Clear all")
        clear_btn.setToolTip("Deselect every prompt")
        clear_btn.clicked.connect(self.prompt_list.clearSelection)
        row.addWidget(clear_btn)

        selected_label = QLabel("0 selected")
        self._selected_label = selected_label
        self.prompt_list.itemSelectionChanged.connect(self._update_selected_label)
        row.addStretch(1)
        row.addWidget(selected_label)
        layout.addLayout(row)

        batch_label = QLabel("Batch count per prompt")
        batch_label.setStyleSheet("color: #444; font-size: 11px; margin-top: 8px;")
        layout.addWidget(batch_label)
        self.batch_spin = QSpinBox()
        self.batch_spin.setRange(1, 20)
        self.batch_spin.setValue(1)
        layout.addWidget(self.batch_spin)

        self.generate_btn = QPushButton("⚡  Generate")
        self.generate_btn.setStyleSheet(
            "QPushButton { padding: 10px; font-weight: 600; background: #2563eb; color: white; border-radius: 4px; }"
            "QPushButton:disabled { background: #9ca3af; }"
            "QPushButton:hover { background: #1d4ed8; }"
        )
        self.generate_btn.clicked.connect(self.on_generate)
        layout.addWidget(self.generate_btn)

        return w

    def _populate_prompts(self) -> None:
        by_category: dict[str, list[PromptEntry]] = self.library.categories()
        for category in sorted(by_category.keys()):
            header_item = QListWidgetItem(f"── {category.upper()} ──")
            header_item.setFlags(Qt.ItemFlag.NoItemFlags)  # non-selectable divider
            self.prompt_list.addItem(header_item)
            for p in by_category[category]:
                item = QListWidgetItem(p.label)
                item.setData(Qt.ItemDataRole.UserRole, p.id)
                item.setToolTip(p.prompt)
                self.prompt_list.addItem(item)

    def _build_center_pane(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        header = QLabel("HISTORY")
        header.setStyleSheet("font-weight: 600; color: #444; letter-spacing: 0.08em;")
        layout.addWidget(header)

        self.history_list = QListWidget()
        self.history_list.setViewMode(QListView.ViewMode.IconMode)
        self.history_list.setIconSize(QSize(180, 180))
        self.history_list.setGridSize(QSize(200, 230))
        self.history_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.history_list.setMovement(QListView.Movement.Static)
        self.history_list.setSpacing(10)
        self.history_list.setWordWrap(True)
        self.history_list.setUniformItemSizes(True)
        self.history_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.history_list.customContextMenuRequested.connect(self._show_history_menu)
        self.history_list.itemDoubleClicked.connect(self._on_history_double_clicked)
        layout.addWidget(self.history_list, stretch=1)

        return w

    def _build_right_pane(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        header = QLabel("SET")
        header.setStyleSheet("font-weight: 600; color: #444; letter-spacing: 0.08em;")
        layout.addWidget(header)

        hint = QLabel(
            "Promoted textures land here. Set a role (becomes the material ID in Phase 2)."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #888; font-size: 11px;")
        layout.addWidget(hint)

        self.set_list = QListWidget()
        self.set_list.setSpacing(2)
        layout.addWidget(self.set_list, stretch=1)

        # Bake controls at the bottom — invokes texture-baker on the whole project.
        self._bake_log = QPlainTextEdit()
        self._bake_log.setReadOnly(True)
        self._bake_log.setMaximumHeight(120)
        self._bake_log.setStyleSheet(
            "QPlainTextEdit { background: #111; color: #d4d4d4; "
            "font-family: monospace; font-size: 10px; border: 0; }"
        )
        self._bake_log.setVisible(False)
        layout.addWidget(self._bake_log)

        self.bake_btn = QPushButton("🧱  Bake → PBR + Godot script")
        self.bake_btn.setToolTip("")
        self.bake_btn.setStyleSheet(
            "QPushButton { padding: 10px; font-weight: 600; background: #16a34a; color: white; border-radius: 4px; }"
            "QPushButton:disabled { background: #9ca3af; }"
            "QPushButton:hover { background: #15803d; }"
        )
        self.bake_btn.clicked.connect(self.on_bake)
        layout.addWidget(self.bake_btn)

        return w

    # -- Status bar --------------------------------------------------------

    def _update_status(self, message: str | None = None) -> None:
        parts = []
        if self.project is not None:
            parts.append(self.project.name)
            if self.project.folder is not None:
                parts.append(str(self.project.folder))
        parts.append(f"in-flight: {self.in_flight}")
        if message:
            parts.append(message)
        self.statusBar().showMessage("  •  ".join(parts))

    def _update_selected_label(self) -> None:
        n = len(self.selected_prompt_entries())
        self._selected_label.setText(f"{n} selected")

    # -- Prompt selection --------------------------------------------------

    def selected_prompt_entries(self) -> list[PromptEntry]:
        ids: list[str] = []
        for item in self.prompt_list.selectedItems():
            pid = item.data(Qt.ItemDataRole.UserRole)
            if pid:
                ids.append(pid)
        return [p for p in self.library.prompts if p.id in ids]

    # -- Project open/new --------------------------------------------------

    def on_new_project(self) -> None:
        parent = QFileDialog.getExistingDirectory(
            self,
            "Choose parent folder for the new project",
            str(Path.home()),
        )
        if not parent:
            return
        name, ok = QInputDialog.getText(
            self, "Project name", "Name:", text="hades_terrain"
        )
        if not ok:
            return
        name = name.strip()
        if not name:
            QMessageBox.warning(self, "Invalid name", "Project name cannot be empty.")
            return
        folder = Path(parent) / name
        if folder.exists() and any(folder.iterdir()):
            reply = QMessageBox.question(
                self,
                "Folder not empty",
                f"{folder} already exists and is not empty. Open it as an existing project?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            try:
                project = proj_mod.open_project(folder)
            except Exception as exc:
                QMessageBox.critical(self, "Open failed", str(exc))
                return
        else:
            try:
                project = proj_mod.new_project(folder, name)
            except Exception as exc:
                QMessageBox.critical(self, "Create failed", str(exc))
                return
        self._load_project_into_ui(project)

    def on_open_project(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Open project folder",
            str(Path.home()),
        )
        if not folder:
            return
        try:
            project = proj_mod.open_project(Path(folder))
        except Exception as exc:
            QMessageBox.critical(self, "Open failed", str(exc))
            return
        self._load_project_into_ui(project)

    def _load_project_into_ui(self, project: Project) -> None:
        self.project = project
        self._refresh_history()
        self._refresh_set()
        self._update_bake_button()
        self._update_status(f"Opened {project.name}")
        if project.folder is not None:
            self._remember_recent(project.folder)

    # -- Persistent recents ------------------------------------------------

    def _recent_list(self) -> list[str]:
        raw = self._settings.value("recent_projects", [])
        if raw is None:
            return []
        if isinstance(raw, str):
            return [raw] if raw else []
        if isinstance(raw, list):
            return [str(p) for p in raw if p]
        return []

    def _remember_recent(self, folder: Path) -> None:
        path_str = str(folder.resolve())
        recent = [p for p in self._recent_list() if p != path_str]
        recent.insert(0, path_str)
        recent = recent[:RECENT_LIMIT]
        self._settings.setValue("recent_projects", recent)
        self._settings.setValue("last_project", path_str)
        self._rebuild_recent_menu()

    def _drop_recent(self, path_str: str) -> None:
        recent = [p for p in self._recent_list() if p != path_str]
        self._settings.setValue("recent_projects", recent)
        if self._settings.value("last_project", "") == path_str:
            self._settings.setValue("last_project", "")
        self._rebuild_recent_menu()

    def _clear_recent(self) -> None:
        self._settings.setValue("recent_projects", [])
        self._settings.setValue("last_project", "")
        self._rebuild_recent_menu()

    def _shorten_path(self, path_str: str) -> str:
        home = str(Path.home())
        s = path_str
        if s.startswith(home):
            s = "~" + s[len(home):]
        if len(s) > 64:
            s = "…" + s[-62:]
        return s

    def _rebuild_recent_menu(self) -> None:
        if not hasattr(self, "_recent_menu") or self._recent_menu is None:
            return
        self._recent_menu.clear()
        recent = self._recent_list()
        if not recent:
            placeholder = self._recent_menu.addAction("(no recent projects)")
            placeholder.setEnabled(False)
            return
        for path_str in recent:
            action: QAction = self._recent_menu.addAction(self._shorten_path(path_str))
            action.setToolTip(path_str)
            action.triggered.connect(lambda _checked=False, p=path_str: self._open_recent(p))
        self._recent_menu.addSeparator()
        clear_action: QAction = self._recent_menu.addAction("Clear Recent")
        clear_action.triggered.connect(self._clear_recent)

    def _open_recent(self, path_str: str) -> None:
        folder = Path(path_str)
        if not (folder / "project.json").exists():
            QMessageBox.warning(
                self, "Project missing",
                f"{path_str} no longer contains a project.json. Removing from recent.",
            )
            self._drop_recent(path_str)
            return
        try:
            project = proj_mod.open_project(folder)
        except Exception as exc:
            QMessageBox.critical(self, "Failed to open", f"{exc}")
            self._drop_recent(path_str)
            return
        self._load_project_into_ui(project)

    def _try_load_last_project(self) -> None:
        last = self._settings.value("last_project", "")
        last_str = str(last).strip() if last else ""
        if not last_str:
            return
        folder = Path(last_str)
        if not folder.exists() or not (folder / "project.json").exists():
            # Stale entry — silently prune.
            self._drop_recent(last_str)
            return
        try:
            project = proj_mod.open_project(folder)
        except Exception:
            self._drop_recent(last_str)
            return
        self._load_project_into_ui(project)

    # -- History grid ------------------------------------------------------

    def _refresh_history(self) -> None:
        self.history_list.clear()
        if self.project is None:
            return
        for entry in reversed(self.project.history):
            self._add_history_item(entry)

    def _add_history_item(self, entry: HistoryEntry) -> None:
        assert self.project is not None
        assert self.project.folder is not None
        abs_path = self.project.folder / entry.path
        pixmap = QPixmap(str(abs_path))
        icon = QIcon(pixmap) if not pixmap.isNull() else QIcon()
        label_text = f"{entry.prompt_id}\n{entry.created[:19].replace('T', ' ')}"
        item = QListWidgetItem(icon, label_text)
        item.setData(Qt.ItemDataRole.UserRole, entry.id)
        item.setToolTip(entry.prompt_used)
        self.history_list.insertItem(0, item)

    def _show_history_menu(self, pos) -> None:
        item = self.history_list.itemAt(pos)
        if item is None:
            return
        image_id = item.data(Qt.ItemDataRole.UserRole)
        if not image_id:
            return
        assert self.project is not None

        menu = QMenu(self)
        in_set = self.project.set_contains(image_id)
        promote_act = menu.addAction("Already in set" if in_set else "Promote to set")
        promote_act.setEnabled(not in_set)
        menu.exec(self.history_list.viewport().mapToGlobal(pos))
        if menu.activeAction() is promote_act and not in_set:
            self.on_promote_requested(image_id)

    def _on_history_double_clicked(self, item: QListWidgetItem) -> None:
        image_id = item.data(Qt.ItemDataRole.UserRole)
        if not image_id or self.project is None:
            return
        if not self.project.set_contains(image_id):
            self.on_promote_requested(image_id)

    # -- Set list ----------------------------------------------------------

    def _refresh_set(self) -> None:
        self.set_list.clear()
        if self.project is None or self.project.folder is None:
            return
        for s_entry in self.project.set:
            history_entry = self.project.history_by_id(s_entry.id)
            if history_entry is None:
                continue
            abs_path = self.project.folder / history_entry.path
            pixmap = QPixmap(str(abs_path))
            widget = SetItemWidget(
                image_id=s_entry.id,
                role=s_entry.role,
                prompt_id=history_entry.prompt_id,
                pixmap=pixmap,
            )
            widget.remove_requested.connect(self.on_demote_requested)
            widget.role_changed.connect(self.on_role_changed)
            item = QListWidgetItem()
            item.setSizeHint(widget.sizeHint())
            self.set_list.addItem(item)
            self.set_list.setItemWidget(item, widget)

    # -- Promote / demote / role -------------------------------------------

    def on_promote_requested(self, image_id: str) -> None:
        if self.project is None:
            return
        proj_mod.promote_to_set(self.project, image_id)
        self._refresh_set()
        self._update_bake_button()

    def on_demote_requested(self, image_id: str) -> None:
        if self.project is None:
            return
        proj_mod.demote_from_set(self.project, image_id)
        self._refresh_set()
        self._update_bake_button()

    def on_role_changed(self, image_id: str, role: str) -> None:
        if self.project is None:
            return
        proj_mod.update_role(self.project, image_id, role)
        self._update_bake_button()

    # -- Bake (invokes texture-baker as a subprocess) ----------------------

    def _texture_baker_dir(self) -> Path | None:
        """Locate the texture-baker project relative to this file's location.
        app.py is at texture-generator/src/texgen_ui/app.py, so we walk up
        3 levels to the repo root and then descend into texture-baker/."""
        candidate = Path(__file__).resolve().parents[3] / "texture-baker"
        if (candidate / "pyproject.toml").exists():
            return candidate
        return None

    def _repo_root(self) -> Path:
        return Path(__file__).resolve().parents[3]

    def _update_bake_button(self) -> None:
        """Enable Bake only when the project is open, set is non-empty, and every
        set item has a role. Tooltip explains why it's disabled."""
        if getattr(self, "bake_btn", None) is None:
            return
        if self._bake_process is not None and self._bake_process.state() != QProcess.ProcessState.NotRunning:
            self.bake_btn.setEnabled(False)
            self.bake_btn.setToolTip("Bake in progress…")
            return
        if self.project is None:
            self.bake_btn.setEnabled(False)
            self.bake_btn.setToolTip("Open or create a project first.")
            return
        if not self.project.set:
            self.bake_btn.setEnabled(False)
            self.bake_btn.setToolTip("Promote at least one history image to the set first.")
            return
        missing_roles = [s for s in self.project.set if not s.role.strip()]
        if missing_roles:
            self.bake_btn.setEnabled(False)
            self.bake_btn.setToolTip(
                f"Assign a role to all {len(self.project.set)} set items "
                f"({len(missing_roles)} still blank)."
            )
            return
        if self._texture_baker_dir() is None:
            self.bake_btn.setEnabled(False)
            self.bake_btn.setToolTip(
                "texture-baker not found. Expected a sibling `texture-baker/` folder."
            )
            return
        self.bake_btn.setEnabled(True)
        self.bake_btn.setToolTip(
            f"Run texture-baker process on {self.project.name} "
            f"({len(self.project.set)} material(s))."
        )

    def on_bake(self) -> None:
        if self.project is None or self.project.folder is None:
            return
        baker_dir = self._texture_baker_dir()
        if baker_dir is None:
            QMessageBox.critical(
                self, "Bake unavailable",
                "Could not locate texture-baker. Expected a sibling `texture-baker/` folder.",
            )
            return

        self._bake_log.clear()
        self._bake_log.setVisible(True)
        self._append_bake_log(
            f"$ uv run --project {baker_dir} texture-baker process {self.project.folder}"
        )

        self._bake_process = QProcess(self)
        self._bake_process.setProgram("uv")
        self._bake_process.setArguments([
            "run", "--project", str(baker_dir),
            "texture-baker", "process", str(self.project.folder),
        ])
        # Run from the repo root so dotenv finds .env.
        self._bake_process.setWorkingDirectory(str(self._repo_root()))
        self._bake_process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._bake_process.readyReadStandardOutput.connect(self._on_bake_output)
        self._bake_process.finished.connect(self._on_bake_finished)
        self._bake_process.errorOccurred.connect(self._on_bake_error)

        self._update_bake_button()
        self._update_status("Baking…")
        self._bake_process.start()

    def _append_bake_log(self, text: str) -> None:
        self._bake_log.appendPlainText(text.rstrip())
        bar = self._bake_log.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_bake_output(self) -> None:
        if self._bake_process is None:
            return
        data = bytes(self._bake_process.readAllStandardOutput()).decode("utf-8", errors="replace")
        for line in data.splitlines():
            self._append_bake_log(line)
            stripped = line.strip()
            if stripped.startswith("✓") or stripped.startswith("✗") or stripped.startswith("Baking"):
                self._update_status(stripped)

    def _on_bake_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        process = self._bake_process
        self._bake_process = None
        self._update_bake_button()

        if exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            self._update_status("Bake complete.")
            assert self.project is not None and self.project.folder is not None
            baked_dir = self.project.folder / "baked"
            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Icon.Information)
            msg.setWindowTitle("Bake complete")
            msg.setText(f"Baked into {baked_dir}")
            msg.setInformativeText(
                "The Godot import script was written to baked/godot/import_textures.gd. "
                "Copy the baked/ folder into your Godot project's res:// and run the script."
            )
            open_btn = msg.addButton("Open folder", QMessageBox.ButtonRole.AcceptRole)
            msg.addButton(QMessageBox.StandardButton.Close)
            msg.exec()
            if msg.clickedButton() is open_btn:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(baked_dir)))
        else:
            self._update_status(f"Bake failed (exit {exit_code}).")
            tail = "\n".join(self._bake_log.toPlainText().splitlines()[-20:])
            QMessageBox.critical(
                self, "Bake failed",
                f"texture-baker exited with code {exit_code}.\n\nLast output:\n{tail or '(no output)'}",
            )

    def _on_bake_error(self, err: QProcess.ProcessError) -> None:
        # Fires if uv isn't found or the process can't start for another reason.
        self._append_bake_log(f"[process error] {err}")
        if err == QProcess.ProcessError.FailedToStart:
            QMessageBox.critical(
                self, "Could not start bake",
                "Failed to launch `uv`. Make sure uv is installed and on your PATH.",
            )

    # -- Generate ----------------------------------------------------------

    @qasync.asyncSlot()
    async def on_generate(self) -> None:
        if self.project is None:
            QMessageBox.warning(self, "No project", "Open or create a project first.")
            return
        if not fal_wrapper.have_fal_key():
            QMessageBox.critical(
                self,
                "FAL_KEY missing",
                "FAL_KEY environment variable not set. Check your .env file.",
            )
            return
        prompts = self.selected_prompt_entries()
        if not prompts:
            QMessageBox.warning(self, "No prompts", "Select at least one prompt from the list.")
            return

        count = self.batch_spin.value()
        total = len(prompts) * count
        self.in_flight += total
        self.generate_btn.setEnabled(False)
        self._update_status(f"Submitting {total} job(s)…")

        async def on_one_done(entry: HistoryEntry) -> None:
            self.in_flight = max(0, self.in_flight - 1)
            self._add_history_item(entry)
            self._update_status(f"Received {entry.prompt_id}")

        try:
            await gen.run_batch(
                project=self.project,
                library=self.library,
                prompt_entries=prompts,
                count_per_prompt=count,
                on_complete=on_one_done,
            )
            self._update_status("Batch complete.")
        except Exception as exc:
            QMessageBox.critical(self, "Generation failed", str(exc))
        finally:
            self.in_flight = 0
            self.generate_btn.setEnabled(True)
            self._update_status()


# ---------- Entrypoint -------------------------------------------------------


def main() -> None:
    library_path = default_library_path()
    if not library_path.exists():
        raise FileNotFoundError(f"prompts.yaml not found at {library_path}")
    library = load_library(library_path)
    fal_wrapper.ensure_env()

    app = QApplication(sys.argv)
    app.setApplicationName("Texture Generator")
    app.setOrganizationName("remake-texture-editor")

    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    win = MainWindow(library)
    win.show()

    with loop:
        loop.run_forever()


if __name__ == "__main__":
    main()
