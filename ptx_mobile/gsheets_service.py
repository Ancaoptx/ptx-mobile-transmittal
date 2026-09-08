from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from google.oauth2 import service_account
from googleapiclient.discovery import build

from .config import Settings


SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"


class GoogleSheetsError(RuntimeError):
    pass


def spreadsheet_id(url_or_id: str) -> str:
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", url_or_id)
    return m.group(1) if m else url_or_id.strip()


def spreadsheet_url(sheet_id: str) -> str:
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}"


def _a1_quote(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


def _jsonable(value: Any) -> Any:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    if isinstance(value, (datetime, pd.Timestamp)):
        return value.isoformat(sep=" ")
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value


class GoogleSheetsService:
    def __init__(self, settings: Settings):
        self.settings = settings
        info = None
        if settings.google_service_account_b64:
            try:
                decoded = base64.b64decode(settings.google_service_account_b64).decode("utf-8")
                info = json.loads(decoded)
            except Exception as exc:
                raise GoogleSheetsError("GOOGLE_SERVICE_ACCOUNT_B64 không hợp lệ.") from exc
        elif settings.google_service_account_file:
            try:
                info = json.loads(Path(settings.google_service_account_file).read_text(encoding="utf-8"))
            except Exception as exc:
                raise GoogleSheetsError("Không đọc được GOOGLE_SERVICE_ACCOUNT_FILE.") from exc
        else:
            raise GoogleSheetsError("Chưa có Google service-account credential.")

        credentials = service_account.Credentials.from_service_account_info(
            info, scopes=[SHEETS_SCOPE, DRIVE_SCOPE]
        )
        self.sheets = build("sheets", "v4", credentials=credentials, cache_discovery=False)
        self.drive = build("drive", "v3", credentials=credentials, cache_discovery=False)

    def ping(self) -> None:
        # A light read against the already-known master sheet.
        self.sheets.spreadsheets().get(
            spreadsheetId=spreadsheet_id(self.settings.google_master_url),
            fields="spreadsheetId",
        ).execute()

    def _get_values(self, sheet_url: str, range_a1: str) -> list[list[Any]]:
        result = (
            self.sheets.spreadsheets()
            .values()
            .get(spreadsheetId=spreadsheet_id(sheet_url), range=range_a1)
            .execute()
        )
        return result.get("values", [])

    def _update_values(self, sheet_url: str, range_a1: str, values: list[list[Any]]) -> None:
        (
            self.sheets.spreadsheets()
            .values()
            .update(
                spreadsheetId=spreadsheet_id(sheet_url),
                range=range_a1,
                valueInputOption="RAW",
                body={"values": values},
            )
            .execute()
        )

    def _sheet_map(self, sheet_url: str) -> dict[str, int]:
        meta = (
            self.sheets.spreadsheets()
            .get(
                spreadsheetId=spreadsheet_id(sheet_url),
                fields="sheets.properties(sheetId,title,index)",
            )
            .execute()
        )
        return {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}

    def check_if_link_for_job_exist(self, master_url: str, job_number: str) -> str | None:
        values = self._get_values(master_url, "'REGISTER'!A:D")
        target = job_number[3:]
        found = False
        for row in values:
            col_a = str(row[0]) if len(row) > 0 else ""
            if col_a == target:
                found = True
                url = str(row[3]).strip() if len(row) > 3 else ""
                return url or None
        if not found:
            raise GoogleSheetsError(
                f"CÔNG TRÌNH {job_number} CHƯA CÓ TRONG PTX-TENDER GSHEET. "
                "Hãy tạo hàng TENDER cho job này rồi chạy lại."
            )
        return None

    def write_url_to_master(self, master_url: str, job_number: str, url: str) -> None:
        values = self._get_values(master_url, "'REGISTER'!A:D")
        target = job_number[3:]
        for idx, row in enumerate(values, start=1):
            col_a = str(row[0]) if row else ""
            if col_a == target:
                self._update_values(master_url, f"'REGISTER'!D{idx}", [[url]])
                return
        raise GoogleSheetsError(f"Không tìm thấy job {job_number} trong REGISTER để ghi URL.")

    def create_job_sheet_from_template(self, template_url: str, name: str) -> str:
        new_file = (
            self.drive.files()
            .create(
                body={"name": name, "mimeType": "application/vnd.google-apps.spreadsheet"},
                fields="id",
            )
            .execute()
        )
        new_id = new_file["id"]

        if self.settings.new_sheet_share_with_email:
            self.drive.permissions().create(
                fileId=new_id,
                body={
                    "type": "user",
                    "role": "writer",
                    "emailAddress": self.settings.new_sheet_share_with_email,
                },
                sendNotificationEmail=False,
            ).execute()
        elif self.settings.new_sheet_share_anyone_writer:
            self.drive.permissions().create(
                fileId=new_id,
                body={"type": "anyone", "role": "writer"},
            ).execute()

        template_id = spreadsheet_id(template_url)
        source_meta = (
            self.sheets.spreadsheets()
            .get(
                spreadsheetId=template_id,
                fields="sheets.properties(sheetId,title,index)",
            )
            .execute()
        )

        # Default sheet in a new Google spreadsheet.
        dest_meta = (
            self.sheets.spreadsheets()
            .get(spreadsheetId=new_id, fields="sheets.properties(sheetId,title)")
            .execute()
        )
        default_sheet_ids = [s["properties"]["sheetId"] for s in dest_meta.get("sheets", [])]

        for src_sheet in source_meta.get("sheets", []):
            props = src_sheet["properties"]
            copied = (
                self.sheets.spreadsheets()
                .sheets()
                .copyTo(
                    spreadsheetId=template_id,
                    sheetId=props["sheetId"],
                    body={"destinationSpreadsheetId": new_id},
                )
                .execute()
            )
            copied_id = copied["sheetId"]
            self.sheets.spreadsheets().batchUpdate(
                spreadsheetId=new_id,
                body={
                    "requests": [
                        {
                            "updateSheetProperties": {
                                "properties": {
                                    "sheetId": copied_id,
                                    "title": props["title"],
                                    "index": props.get("index", 0),
                                },
                                "fields": "title,index",
                            }
                        }
                    ]
                },
            ).execute()

        if default_sheet_ids:
            self.sheets.spreadsheets().batchUpdate(
                spreadsheetId=new_id,
                body={
                    "requests": [
                        {"deleteSheet": {"sheetId": sid}}
                        for sid in default_sheet_ids
                    ]
                },
            ).execute()

        return spreadsheet_url(new_id)

    def get_url_of_job_googlesheet(
        self, master_url: str, job_number: str, template_url: str, worksheet_name: str
    ) -> str:
        existing = self.check_if_link_for_job_exist(master_url, job_number)
        if existing:
            return existing
        new_url = self.create_job_sheet_from_template(template_url, worksheet_name)
        self.write_url_to_master(master_url, job_number, new_url)
        return new_url

    def duplicate_template_sheet(self, target_url: str, template_title: str, new_title: str) -> None:
        sheet_map = self._sheet_map(target_url)
        if template_title not in sheet_map:
            raise GoogleSheetsError(f"Không tìm thấy template sheet '{template_title}'.")

        requests: list[dict[str, Any]] = []
        if new_title in sheet_map:
            requests.append({"deleteSheet": {"sheetId": sheet_map[new_title]}})
        requests.append(
            {
                "duplicateSheet": {
                    "sourceSheetId": sheet_map[template_title],
                    "newSheetName": new_title,
                }
            }
        )
        self.sheets.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id(target_url), body={"requests": requests}
        ).execute()

    def replace_sheet_with_dataframe(self, target_url: str, title: str, df: pd.DataFrame) -> None:
        sid = spreadsheet_id(target_url)
        quoted = _a1_quote(title)
        # This worksheet was freshly duplicated from the template. Only overwrite
        # the imported Excel rectangle; keep formulas elsewhere in the template.
        rows: list[list[Any]] = [list(df.columns)]
        rows.extend(df.astype(object).where(pd.notna(df), "").values.tolist())
        clean = [[_jsonable(v) for v in row] for row in rows]
        self.sheets.spreadsheets().values().update(
            spreadsheetId=sid,
            range=f"{quoted}!A1",
            valueInputOption="RAW",
            body={"values": clean},
        ).execute()

    def first_empty_row_in_append_data(self, target_url: str) -> int:
        values = self._get_values(target_url, "'append_data'!A:A")
        for idx, row in enumerate(values, start=1):
            if not row or str(row[0]).strip() == "":
                return idx
        return len(values) + 1

    def excel_to_gsheet(
        self,
        local_file: str,
        preferred_sheet: str,
        target_url: str,
        template_sheet: str,
        new_sheet_name: str,
        drawing_series: str,
        revision: str,
        pour: str,
    ) -> None:
        try:
            df = pd.read_excel(local_file, sheet_name="Bill_of_Quantity")
        except Exception:
            df = pd.read_excel(local_file, sheet_name=preferred_sheet)

        self.duplicate_template_sheet(target_url, template_sheet, new_sheet_name)
        self.replace_sheet_with_dataframe(target_url, new_sheet_name, df)
        row = self.first_empty_row_in_append_data(target_url)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self._update_values(
            target_url,
            f"'append_data'!A{row}:G{row}",
            [[new_sheet_name, "xl", "VN", today, drawing_series, revision, pour]],
        )

    def pdf_to_gsheet(
        self,
        target_url: str,
        pdf_filename: str,
        drawing_series: str,
        revision: str,
    ) -> None:
        row = self.first_empty_row_in_append_data(target_url)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self._update_values(
            target_url,
            f"'append_data'!A{row}:F{row}",
            [[pdf_filename.replace(" ", ""), "pdf", "VN", today, drawing_series, revision]],
        )
