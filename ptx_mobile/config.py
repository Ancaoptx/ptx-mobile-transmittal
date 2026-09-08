from __future__ import annotations

import os
from dataclasses import dataclass


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


@dataclass(frozen=True)
class Settings:
    app_username: str
    app_password: str
    flask_secret_key: str
    session_cookie_secure: bool

    dropbox_app_key: str | None
    dropbox_app_secret: str | None
    dropbox_refresh_token: str | None
    dropbox_access_token: str | None
    projects_root: str
    dropbox_path_root_mode: str

    enable_google_sheets: bool
    google_service_account_b64: str | None
    google_service_account_file: str | None
    google_template_url: str
    google_master_url: str
    new_sheet_share_anyone_writer: bool
    new_sheet_share_with_email: str | None

    @classmethod
    def from_env(cls) -> "Settings":
        root = os.getenv("DROPBOX_PROJECTS_ROOT", "/An Cao/PTX Projects").strip()
        if not root.startswith("/"):
            root = "/" + root
        root = root.rstrip("/")

        return cls(
            app_username=os.getenv("APP_USERNAME", "an").strip(),
            app_password=os.getenv("APP_PASSWORD", ""),
            flask_secret_key=os.getenv("FLASK_SECRET_KEY", ""),
            session_cookie_secure=env_bool("SESSION_COOKIE_SECURE", True),
            dropbox_app_key=os.getenv("DROPBOX_APP_KEY") or None,
            dropbox_app_secret=os.getenv("DROPBOX_APP_SECRET") or None,
            dropbox_refresh_token=os.getenv("DROPBOX_REFRESH_TOKEN") or None,
            dropbox_access_token=os.getenv("DROPBOX_ACCESS_TOKEN") or None,
            projects_root=root,
            dropbox_path_root_mode=os.getenv("DROPBOX_PATH_ROOT_MODE", "auto").strip().lower(),
            enable_google_sheets=env_bool("ENABLE_GOOGLE_SHEETS", True),
            google_service_account_b64=os.getenv("GOOGLE_SERVICE_ACCOUNT_B64") or None,
            google_service_account_file=os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE") or None,
            google_template_url=os.getenv(
                "GOOGLE_TEMPLATE_URL",
                "https://docs.google.com/spreadsheets/d/1HAZROXBr23GhbrXGeKooKQr1OIIHvf_PWBzEp5otQog",
            ),
            google_master_url=os.getenv(
                "GOOGLE_MASTER_URL",
                "https://docs.google.com/spreadsheets/d/1rdiYxsq-RGMazWl4zfxo7ODGqwZoXDgWHncoojkHxWQ",
            ),
            new_sheet_share_anyone_writer=env_bool("NEW_SHEET_SHARE_ANYONE_WRITER", False),
            new_sheet_share_with_email=os.getenv("NEW_SHEET_SHARE_WITH_EMAIL") or None,
        )

    def web_config_errors(self) -> list[str]:
        errors: list[str] = []
        if not self.app_password:
            errors.append("APP_PASSWORD chưa được cấu hình.")
        if len(self.flask_secret_key) < 32:
            errors.append("FLASK_SECRET_KEY cần ít nhất 32 ký tự.")
        return errors

    def dropbox_config_errors(self) -> list[str]:
        if self.dropbox_refresh_token and self.dropbox_app_key and self.dropbox_app_secret:
            return []
        if self.dropbox_access_token:
            return []
        return [
            "Cần DROPBOX_REFRESH_TOKEN + DROPBOX_APP_KEY + DROPBOX_APP_SECRET, "
            "hoặc DROPBOX_ACCESS_TOKEN để test."
        ]

    def google_config_errors(self) -> list[str]:
        if not self.enable_google_sheets:
            return []
        if self.google_service_account_b64 or self.google_service_account_file:
            return []
        return ["Google Sheets đang bật nhưng chưa có service-account credential."]
