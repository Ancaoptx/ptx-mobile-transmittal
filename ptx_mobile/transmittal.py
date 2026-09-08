from __future__ import annotations

import os
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import PurePosixPath

from .config import Settings
from .dropbox_store import DropboxStore, DropboxMoveUncertain, Entry, join_path
from .filename_parser import destination_subfolder, parse_file_info
from .models import ExistingDrawing, FilePlan, RunResult


class TransmittalError(RuntimeError):
    pass


_transfer_lock = threading.Lock()


class TransmittalService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.store = DropboxStore(settings)
        self.gsheets = None
        if settings.enable_google_sheets:
            from .gsheets_service import GoogleSheetsService
            self.gsheets = GoogleSheetsService(settings)
        self._job_url_cache: dict[str, str] = {}

    @property
    def dump_path(self) -> str:
        return join_path(self.settings.projects_root, "DUMP")

    def preflight(self) -> dict[str, str]:
        info: dict[str, str] = {}
        info["dropbox"] = f"Connected: {self.store.ping()}"
        # Verify root + DUMP are reachable.
        self.store.list_folder(self.settings.projects_root)
        self.store.list_folder(self.dump_path)
        if self.gsheets:
            self.gsheets.ping()
            info["google"] = "Connected"
        else:
            info["google"] = "Disabled"
        return info

    def _job_folders(self) -> list[Entry]:
        return [e for e in self.store.list_folder(self.settings.projects_root) if e.is_folder]

    def _find_job_folder(self, job_number: str, folders: list[Entry]) -> Entry | None:
        for folder in folders:
            if folder.name[:9] == job_number:
                return folder
        return None

    def _list_existing_drawings(self, destination_folder: str) -> list[ExistingDrawing]:
        if not self.store.exists(destination_folder):
            return []
        out: list[ExistingDrawing] = []
        for e in self.store.list_folder(destination_folder):
            if not e.is_file:
                continue
            info = parse_file_info(e.name)
            if not info.supported or not info.drawing_number or info.revision is None:
                continue
            out.append(
                ExistingDrawing(
                    filename=e.name,
                    revision=info.revision,
                    drawing_number=info.drawing_number,
                    pour=info.pour,
                    path=e.path,
                )
            )
        return out

    def plan_file(self, filename: str, job_folders: list[Entry] | None = None) -> FilePlan:
        if not filename or '/' in filename or '\\' in filename or filename in {'.', '..'}:
            raise TransmittalError("Tên file không hợp lệ; chỉ chọn file trực tiếp trong DUMP.")
        source_path = join_path(self.dump_path, filename)
        info = parse_file_info(filename)

        if not info.supported:
            return FilePlan(
                filename=filename,
                source_path=source_path,
                status="ignored",
                file_info=info,
                message="Không phải file PTX thuộc loại pdf/dwg/xls/xlsx/xlsm/cpt.",
            )

        if not info.job_number or not info.drawing_number or info.revision is None:
            return FilePlan(
                filename=filename,
                source_path=source_path,
                status="error",
                file_info=info,
                message="Tên file không đúng format PTX cũ nên không đọc đủ Job/Drawing/Revision.",
            )

        folders = job_folders if job_folders is not None else self._job_folders()
        job_folder = self._find_job_folder(info.job_number, folders)
        if not job_folder:
            return FilePlan(
                filename=filename,
                source_path=source_path,
                status="error",
                file_info=info,
                message=(
                    f"Chưa có thư mục công trình bắt đầu bằng {info.job_number} trong PTX Projects."
                ),
            )

        subfolder = destination_subfolder(info)
        if not subfolder:
            return FilePlan(
                filename=filename,
                source_path=source_path,
                status="error",
                file_info=info,
                job_folder=job_folder.name,
                message="Không xác định được thư mục đích.",
            )

        destination_folder = join_path(self.settings.projects_root, job_folder.name, subfolder)
        destination_path = join_path(destination_folder, filename)
        existing = self._list_existing_drawings(destination_folder)
        conflicts = [
            x
            for x in existing
            if x.drawing_number == info.drawing_number and x.pour == info.pour
        ]
        lower = [x for x in conflicts if info.revision < x.revision]
        status = "warning" if lower else "ready"
        message = "Sẵn sàng"
        if lower:
            newer = ", ".join(f"{x.filename} (Rev {x.revision})" for x in lower)
            message = f"Revision đang gửi ({info.revision}) thấp hơn file hiện có: {newer}"

        return FilePlan(
            filename=filename,
            source_path=source_path,
            status=status,
            file_info=info,
            job_folder=job_folder.name,
            destination_folder=destination_folder,
            destination_path=destination_path,
            conflicts=conflicts,
            lower_revision_conflicts=lower,
            message=message,
        )

    def scan(self) -> list[FilePlan]:
        folders = self._job_folders()
        dump_entries = [e for e in self.store.list_folder(self.dump_path) if e.is_file]
        return [self.plan_file(e.name, folders) for e in sorted(dump_entries, key=lambda x: x.name.lower())]

    def _url_from_url_text(self, text: str | None) -> str | None:
        if not text:
            return None
        for line in text.splitlines():
            if line.startswith("URL="):
                value = line[4:].strip()
                return value if value.lower().startswith("http") else None
        return None

    def _url_from_gsheet_text(self, text: str | None) -> str | None:
        if not text:
            return None
        # .gsheet files are JSON-ish: {"url": "https://..."}
        import json
        try:
            data = json.loads(text)
            url = str(data.get("url", "")).strip()
            return url if url.lower().startswith("http") else None
        except Exception:
            return None

    def _create_url_shortcut_text(self, url: str) -> str:
        if not url.lower().startswith("http"):
            raise TransmittalError(f"Invalid Google Sheet URL: {url}")
        return f"[InternetShortcut]\nURL={url}\n"

    def _resolve_job_sheet_url(self, plan: FilePlan) -> str | None:
        if not self.gsheets:
            return None
        info = plan.file_info
        assert info and info.job_number and plan.job_folder
        if info.job_number in self._job_url_cache:
            return self._job_url_cache[info.job_number]

        master_url = self.settings.google_master_url
        template_url = self.settings.google_template_url
        ss_url = self.gsheets.check_if_link_for_job_exist(master_url, info.job_number)

        job_root = join_path(self.settings.projects_root, plan.job_folder)
        url_filename = f"{info.job_number} BOQ Master Sheet.url"
        gsheet_filename = f"{info.job_number} BOQ Master Sheet.gsheet"
        url_path = join_path(job_root, url_filename)
        gsheet_path = join_path(job_root, gsheet_filename)

        url_file_exists = self.store.exists(url_path)
        file_url = self._url_from_url_text(self.store.read_text(url_path))
        if file_url is None:
            file_url = self._url_from_gsheet_text(self.store.read_text(gsheet_path))

        if ss_url is not None and not url_file_exists:
            self.store.upload_text(url_path, self._create_url_shortcut_text(ss_url))
            file_url = ss_url

        if ss_url is None and file_url is not None:
            ss_url = file_url
            self.gsheets.write_url_to_master(master_url, info.job_number, ss_url)
            if not self.store.exists(url_path):
                self.store.upload_text(url_path, self._create_url_shortcut_text(ss_url))

        if file_url is None and ss_url is not None:
            file_url = ss_url
            self.store.upload_text(url_path, self._create_url_shortcut_text(file_url))

        if file_url is not None and ss_url is not None and file_url != ss_url:
            raise TransmittalError(
                f"URL conflict: {plan.job_folder}/{url_filename} = {file_url}, "
                f"nhưng Google REGISTER = {ss_url}. Hãy sửa conflict rồi chạy lại."
            )

        if file_url is None and ss_url is None:
            ss_url = self.gsheets.get_url_of_job_googlesheet(
                master_url,
                info.job_number,
                template_url,
                f"{info.job_number} BOQ Master Sheet",
            )
            self.store.upload_text(url_path, self._create_url_shortcut_text(ss_url))
            file_url = ss_url

        assert ss_url is not None
        self._job_url_cache[info.job_number] = ss_url
        return ss_url

    def _archive_existing(self, existing: ExistingDrawing, destination_folder: str) -> str:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        archive_folder = join_path(destination_folder, f"Rev {existing.revision}", today)
        self.store.ensure_folder(archive_folder)
        target = join_path(archive_folder, existing.filename)
        if self.store.exists(target):
            # Avoid the recursive same-date clash bug in the old helper.
            stamp = datetime.now(timezone.utc).strftime("%H%M%S_%f") + '_' + uuid.uuid4().hex[:8]
            extra = join_path(archive_folder, stamp)
            self.store.ensure_folder(extra)
            target = join_path(extra, existing.filename)
        self.store.move(existing.path, target)
        return target

    def _download_excel_temp(self, plan: FilePlan) -> str | None:
        info = plan.file_info
        if not info or info.extension not in {"xls", "xlsx", "xlsm"}:
            return None
        data = self.store.download_bytes(plan.source_path)
        suffix = "." + info.extension
        fd, path = tempfile.mkstemp(prefix="ptx_", suffix=suffix)
        os.close(fd)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def _update_google_after_move(self, plan: FilePlan, ss_url: str | None, temp_excel: str | None) -> bool | None:
        if not self.gsheets or not ss_url:
            return None
        info = plan.file_info
        assert info and info.drawing_number and info.drawing_series and info.revision is not None

        if info.extension in {"xls", "xlsx", "xlsm"}:
            if not temp_excel:
                raise TransmittalError("Thiếu file Excel tạm để cập nhật Google Sheet.")
            new_sheet_name = plan.filename[10: -len(info.extension) - 1].replace(" ", "")
            if str(info.drawing_number[-1]) != "1":
                self.gsheets.excel_to_gsheet(
                    temp_excel,
                    "Thong_ke",
                    ss_url,
                    "reo_template",
                    new_sheet_name,
                    info.drawing_series,
                    info.revision,
                    info.pour,
                )
            else:
                self.gsheets.excel_to_gsheet(
                    temp_excel,
                    "Extensions",
                    ss_url,
                    "pt_template",
                    new_sheet_name,
                    info.drawing_series,
                    info.revision,
                    info.pour,
                )
            return True

        if info.extension == "pdf":
            self.gsheets.pdf_to_gsheet(
                ss_url,
                plan.filename,
                info.drawing_series,
                info.revision,
            )
            return True
        return None

    def execute_one(self, filename: str, force_lower_revision: bool = False) -> RunResult:
        # Shared by requests in the configured single-worker server.
        if not _transfer_lock.acquire(blocking=False):
            return RunResult(filename, False, "busy", "Đang chuyển file khác. Chờ xong rồi quét lại DUMP.")
        try:
            return self._execute_one(filename, force_lower_revision)
        except Exception as exc:
            return RunResult(filename, False, "error", str(exc))
        finally:
            _transfer_lock.release()

    def _execute_one(self, filename: str, force_lower_revision: bool = False) -> RunResult:
        plan = self.plan_file(filename)
        if not plan.can_run:
            return RunResult(filename, False, plan.status, plan.message)
        if plan.needs_force and not force_lower_revision:
            return RunResult(
                filename,
                False,
                "needs_confirmation",
                "Revision thấp hơn file đang có. Chưa chạy vì chưa xác nhận.",
            )

        assert plan.file_info and plan.destination_folder and plan.destination_path
        temp_excel = None
        archived: list[tuple[str, str]] = []
        moved = False
        try:
            if not self.store.exists(plan.source_path):
                return RunResult(filename, False, "source_missing", "File không còn trong DUMP. Hãy quét lại; chưa thay đổi thư mục đích.")
            # Resolve all external dependencies before changing Dropbox when possible.
            ss_url = self._resolve_job_sheet_url(plan)
            if self.gsheets:
                temp_excel = self._download_excel_temp(plan)

            self.store.ensure_folder(plan.destination_folder)

            # Re-check destination right before moving, then archive matching drawing/pour.
            refreshed = self.plan_file(filename)
            if not refreshed.can_run or refreshed.destination_path != plan.destination_path:
                raise TransmittalError("Thư mục đích đã thay đổi. Hãy quét lại DUMP.")
            if refreshed.needs_force and not force_lower_revision:
                return RunResult(
                    filename,
                    False,
                    "needs_confirmation",
                    "Revision vừa phát hiện thấp hơn file đang có. Chưa chạy.",
                )
            for existing in refreshed.conflicts:
                archive_path = self._archive_existing(existing, plan.destination_folder)
                archived.append((existing.path, archive_path))

            # Exact same target may exist even if it was not parseable. Archive it safely.
            if self.store.exists(plan.destination_path):
                exact_info = parse_file_info(filename)
                existing = ExistingDrawing(
                    filename=filename,
                    revision=exact_info.revision or "UNKNOWN",
                    drawing_number=exact_info.drawing_number or "UNKNOWN",
                    pour=exact_info.pour,
                    path=plan.destination_path,
                )
                archive_path = self._archive_existing(existing, plan.destination_folder)
                archived.append((existing.path, archive_path))

            self.store.move(plan.source_path, plan.destination_path)
            moved = True

            google_updated = self._update_google_after_move(plan, ss_url, temp_excel)
            return RunResult(
                filename=filename,
                ok=True,
                status="done",
                message="Đã transmittal thành công.",
                destination_path=plan.destination_path,
                google_updated=google_updated,
            )
        except Exception as exc:
            status = "error"
            message = str(exc)
            if moved:
                status = "google_pending"
                message = "Đã chuyển file Dropbox, nhưng chưa cập nhật xong Google Sheets: " + message
            elif isinstance(exc, DropboxMoveUncertain):
                status = "needs_review"
                message += " Các bản đã lưu: " + "; ".join(path for _, path in archived)
            else:
                restore_errors = []
                for original, archive_path in reversed(archived):
                    try:
                        self.store.move(archive_path, original)
                    except Exception as restore_exc:
                        restore_errors.append(f"{archive_path} -> {original}: {restore_exc}")
                if restore_errors:
                    status = "needs_review"
                    message += " | Chưa khôi phục được: " + " | ".join(restore_errors)
                elif archived:
                    message += " | Đã đưa các bản cũ về thư mục hiện hành."
            return RunResult(
                filename=filename,
                ok=False,
                status=status,
                message=message,
                destination_path=plan.destination_path,
            )
        finally:
            if temp_excel:
                try:
                    os.unlink(temp_excel)
                except OSError:
                    pass
