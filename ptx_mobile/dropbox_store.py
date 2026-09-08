from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath

import dropbox
from dropbox.common import PathRoot
from dropbox.exceptions import ApiError
from dropbox.files import FileMetadata, FolderMetadata, WriteMode

from .config import Settings


class DropboxStoreError(RuntimeError):
    pass


class DropboxMoveUncertain(DropboxStoreError):
    """A move may have completed; manual reconciliation is required."""


@dataclass(frozen=True)
class Entry:
    name: str
    path: str
    is_file: bool
    is_folder: bool


def join_path(*parts: str) -> str:
    cleaned: list[str] = []
    for i, p in enumerate(parts):
        if not p:
            continue
        if i == 0:
            cleaned.append(p.rstrip("/"))
        else:
            cleaned.append(p.strip("/"))
    out = "/".join(cleaned)
    if not out.startswith("/"):
        out = "/" + out
    return str(PurePosixPath(out))


class DropboxStore:
    def __init__(self, settings: Settings):
        self.settings = settings
        if settings.dropbox_refresh_token and settings.dropbox_app_key and settings.dropbox_app_secret:
            dbx = dropbox.Dropbox(
                oauth2_refresh_token=settings.dropbox_refresh_token,
                app_key=settings.dropbox_app_key,
                app_secret=settings.dropbox_app_secret,
                timeout=60,
            )
        elif settings.dropbox_access_token:
            dbx = dropbox.Dropbox(settings.dropbox_access_token, timeout=60)
        else:
            raise DropboxStoreError("Dropbox credential chưa được cấu hình.")

        try:
            account = dbx.users_get_current_account()
        except Exception as exc:
            raise DropboxStoreError(f"Dropbox login thất bại: {exc}") from exc

        self._account_name = account.name.display_name
        self._path_root_description = "home namespace"
        mode = settings.dropbox_path_root_mode
        if mode not in {"auto", "home", "root"}:
            raise DropboxStoreError("DROPBOX_PATH_ROOT_MODE phải là auto, home hoặc root.")

        use_root = mode == "root"
        if mode == "auto":
            home_path = getattr(account.root_info, "home_path", None)
            if home_path:
                configured = settings.projects_root.lower()
                hp = str(home_path).rstrip("/").lower()
                if configured == hp or configured.startswith(hp + "/"):
                    use_root = True

        if use_root:
            root_ns = getattr(account.root_info, "root_namespace_id", None)
            if not root_ns:
                raise DropboxStoreError("Dropbox account không cung cấp root_namespace_id.")
            dbx = dbx.with_path_root(PathRoot.root(root_ns))
            self._path_root_description = f"root namespace {root_ns}"

        self.dbx = dbx

    def ping(self) -> str:
        return f"{self._account_name} · {self._path_root_description}"

    def list_folder(self, path: str) -> list[Entry]:
        try:
            result = self.dbx.files_list_folder(path)
            entries = list(result.entries)
            while result.has_more:
                result = self.dbx.files_list_folder_continue(result.cursor)
                entries.extend(result.entries)
        except ApiError as exc:
            raise DropboxStoreError(f"Không đọc được Dropbox folder {path}: {exc}") from exc

        out: list[Entry] = []
        for e in entries:
            out.append(
                Entry(
                    name=e.name,
                    path=e.path_display or e.path_lower or join_path(path, e.name),
                    is_file=isinstance(e, FileMetadata),
                    is_folder=isinstance(e, FolderMetadata),
                )
            )
        return out

    def exists(self, path: str) -> bool:
        try:
            self.dbx.files_get_metadata(path)
            return True
        except ApiError as exc:
            if exc.error.is_path() and exc.error.get_path().is_not_found():
                return False
            raise DropboxStoreError(f"Không kiểm tra được {path}: {exc}") from exc

    def ensure_folder(self, path: str) -> None:
        # Dropbox create_folder is not recursive. Walk each segment.
        current = ""
        for part in PurePosixPath(path).parts:
            if part == "/":
                continue
            current = join_path(current or "/", part)
            if self.exists(current):
                continue
            try:
                self.dbx.files_create_folder_v2(current)
            except ApiError as exc:
                # Another process may have created it between exists/create.
                if not self.exists(current):
                    raise DropboxStoreError(f"Không tạo được folder {current}: {exc}") from exc

    def move(self, src: str, dst: str) -> None:
        source_id = self.dbx.files_get_metadata(src).id
        try:
            self.dbx.files_move_v2(src, dst, autorename=False)
        except Exception as exc:
            # A timeout can arrive after Dropbox has already completed the move.
            try:
                if self.exists(dst) and self.dbx.files_get_metadata(dst).id == source_id:
                    return
                if not isinstance(exc, ApiError):
                    # A transport failure is not a definitive rejection; the
                    # request may still be running even if src is visible now.
                    raise DropboxMoveUncertain(f"Chưa xác định được kết quả chuyển {src} -> {dst}")
                if not self.exists(src) or self.dbx.files_get_metadata(src).id != source_id:
                    raise DropboxMoveUncertain(f"Cần kiểm tra trạng thái chuyển: {src} -> {dst}")
            except Exception as check_exc:
                raise DropboxMoveUncertain(
                    f"Chưa xác định được kết quả chuyển {src} -> {dst}. Kiểm tra Dropbox trước khi chạy lại."
                ) from check_exc
            raise DropboxStoreError(f"Không move được {src} -> {dst}: {exc}") from exc

    def read_text(self, path: str) -> str | None:
        try:
            _meta, response = self.dbx.files_download(path)
            return response.content.decode("utf-8", errors="replace")
        except ApiError:
            return None

    def upload_text(self, path: str, content: str) -> None:
        parent = str(PurePosixPath(path).parent)
        self.ensure_folder(parent)
        try:
            self.dbx.files_upload(
                content.encode("utf-8"),
                path,
                mode=WriteMode.overwrite,
                mute=True,
            )
        except ApiError as exc:
            raise DropboxStoreError(f"Không ghi được {path}: {exc}") from exc

    def download_bytes(self, path: str) -> bytes:
        try:
            _meta, response = self.dbx.files_download(path)
            return response.content
        except ApiError as exc:
            raise DropboxStoreError(f"Không download được {path}: {exc}") from exc
