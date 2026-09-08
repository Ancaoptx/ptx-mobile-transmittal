from __future__ import annotations

from dataclasses import dataclass, field


SUPPORTED_EXTENSIONS = {"pdf", "dwg", "xlsm", "xls", "xlsx", "cpt"}


@dataclass(frozen=True)
class FileInfo:
    filename: str
    extension: str
    file_owner: str
    job_number: str | None
    drawing_number: str | None
    drawing_series: str | None
    revision: str | None
    pour: str

    @property
    def file_type(self) -> str:
        return f"{self.file_owner}_{self.extension}"

    @property
    def supported(self) -> bool:
        return self.file_owner == "PTX" and self.extension in SUPPORTED_EXTENSIONS


@dataclass(frozen=True)
class ExistingDrawing:
    filename: str
    revision: str
    drawing_number: str
    pour: str
    path: str


@dataclass
class FilePlan:
    filename: str
    source_path: str
    status: str
    file_info: FileInfo | None = None
    job_folder: str | None = None
    destination_folder: str | None = None
    destination_path: str | None = None
    conflicts: list[ExistingDrawing] = field(default_factory=list)
    lower_revision_conflicts: list[ExistingDrawing] = field(default_factory=list)
    message: str = ""

    @property
    def can_run(self) -> bool:
        return self.status in {"ready", "warning"}

    @property
    def needs_force(self) -> bool:
        return bool(self.lower_revision_conflicts)


@dataclass
class RunResult:
    filename: str
    ok: bool
    status: str
    message: str
    destination_path: str | None = None
    google_updated: bool | None = None
