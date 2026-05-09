from __future__ import annotations

import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return uuid.uuid4().hex[:8]


class ProjectStyle(BaseModel):
    reference_image: str | None = None
    style_block: str = ""
    negative_block: str = ""
    loras: list[dict] = Field(default_factory=list)


class HistoryEntry(BaseModel):
    id: str
    path: str                 # relative to project root
    prompt_id: str
    prompt_used: str
    seed: int | None = None
    model: str = "fal-ai/fast-sdxl"
    reference: str | None = None
    created: str = Field(default_factory=_now)


class SetEntry(BaseModel):
    id: str
    role: str = ""
    notes: str = ""


class Project(BaseModel):
    version: int = SCHEMA_VERSION
    name: str
    created: str = Field(default_factory=_now)
    updated: str = Field(default_factory=_now)
    style: ProjectStyle = Field(default_factory=ProjectStyle)
    history: list[HistoryEntry] = Field(default_factory=list)
    set: list[SetEntry] = Field(default_factory=list)

    # Not serialized — set after load/new for convenience.
    folder: Path | None = Field(default=None, exclude=True)

    model_config = {"arbitrary_types_allowed": True}

    def touch(self) -> None:
        self.updated = _now()

    def history_by_id(self, image_id: str) -> HistoryEntry | None:
        return next((h for h in self.history if h.id == image_id), None)

    def set_contains(self, image_id: str) -> bool:
        return any(s.id == image_id for s in self.set)


def _manifest_path(folder: Path) -> Path:
    return folder / "project.json"


def _ensure_subdirs(folder: Path) -> None:
    for sub in ("history", "set", "references"):
        (folder / sub).mkdir(parents=True, exist_ok=True)


def new_project(folder: Path, name: str, default_style: ProjectStyle | None = None) -> Project:
    folder = Path(folder).expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    _ensure_subdirs(folder)

    project = Project(
        name=name,
        style=default_style or ProjectStyle(),
        folder=folder,
    )
    save_project(project)
    return project


def open_project(folder: Path) -> Project:
    folder = Path(folder).expanduser().resolve()
    manifest = _manifest_path(folder)
    if not manifest.exists():
        raise FileNotFoundError(f"No project.json in {folder}")
    _ensure_subdirs(folder)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    project = Project.model_validate(data)
    project.folder = folder
    return project


def save_project(project: Project) -> None:
    if project.folder is None:
        raise ValueError("Project has no folder bound — use new_project or open_project")
    project.touch()
    manifest = _manifest_path(project.folder)
    payload = project.model_dump(exclude={"folder"})
    manifest.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def add_history(
    project: Project,
    image_bytes: bytes,
    prompt_id: str,
    prompt_used: str,
    seed: int | None = None,
    model: str = "fal-ai/fast-sdxl",
    reference: str | None = None,
) -> HistoryEntry:
    if project.folder is None:
        raise ValueError("Project has no folder")
    image_id = _new_id()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"{stamp}_{image_id}.png"
    rel = Path("history") / filename
    abs_path = project.folder / rel
    abs_path.write_bytes(image_bytes)

    entry = HistoryEntry(
        id=image_id,
        path=str(rel),
        prompt_id=prompt_id,
        prompt_used=prompt_used,
        seed=seed,
        model=model,
        reference=reference,
    )
    project.history.append(entry)
    save_project(project)
    return entry


def promote_to_set(project: Project, image_id: str, role: str = "") -> SetEntry | None:
    if project.set_contains(image_id):
        return next(s for s in project.set if s.id == image_id)
    history_entry = project.history_by_id(image_id)
    if history_entry is None:
        return None
    if project.folder is None:
        raise ValueError("Project has no folder")

    src = project.folder / history_entry.path
    dst = project.folder / "set" / Path(history_entry.path).name
    if not dst.exists():
        try:
            # symlink first for disk efficiency; fall back to copy if unsupported
            dst.symlink_to(src.resolve())
        except (OSError, NotImplementedError):
            shutil.copy2(src, dst)

    entry = SetEntry(id=image_id, role=role)
    project.set.append(entry)
    save_project(project)
    return entry


def demote_from_set(project: Project, image_id: str) -> None:
    if not project.set_contains(image_id):
        return
    if project.folder is None:
        raise ValueError("Project has no folder")

    # Remove the mirror file in set/ (history is untouched)
    history_entry = project.history_by_id(image_id)
    if history_entry is not None:
        mirror = project.folder / "set" / Path(history_entry.path).name
        if mirror.exists() or mirror.is_symlink():
            mirror.unlink()
    project.set = [s for s in project.set if s.id != image_id]
    save_project(project)


def update_role(project: Project, image_id: str, role: str) -> None:
    for entry in project.set:
        if entry.id == image_id:
            entry.role = role
            save_project(project)
            return
