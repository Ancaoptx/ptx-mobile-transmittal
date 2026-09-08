from __future__ import annotations

import os

from .models import FileInfo, SUPPORTED_EXTENSIONS


def extension(filename: str) -> str:
    return os.path.splitext(filename)[1][1:].lower()


def file_owner(filename: str) -> str:
    return "PTX" if filename[:3] == "PTX" else "unknown"


def parse_file_info(filename: str) -> FileInfo:
    """Port of the old PTX_file_info.py filename logic.

    The original script uses fixed filename positions. This function intentionally
    keeps that convention, but returns a safe FileInfo instead of throwing UI popups.
    """
    ext = extension(filename)
    owner = file_owner(filename)
    job_number = filename[:9] if owner == "PTX" and len(filename) >= 9 else None

    drawing_number = None
    drawing_series = None
    revision = None
    pour = ""

    if owner == "PTX" and ext in SUPPORTED_EXTENSIONS:
        # Same drawing-number convention as the old script.
        if len(filename) > 13:
            drawing_number = filename[10:13] if filename[13] == "-" else filename[10:14]
        elif len(filename) >= 13:
            drawing_number = filename[10:13]

        if drawing_number:
            drawing_series = drawing_number[:-1] + "0"

        first_dash = filename.find("-")
        second_dash = filename.find("-", first_dash + 1) if first_dash >= 0 else -1
        if second_dash >= 0 and second_dash + 1 < len(filename):
            revision = filename[second_dash + 1: second_dash + 2]

        if ext in {"xlsm", "xls", "xlsx"}:
            if filename.count("-") > 2:
                # Keep the original fixed slicing behavior for pour number.
                d1 = filename.find("-")
                d2 = filename.find("-", d1 + 1)
                d3 = filename.find("-", d2 + 1)
                start = d3 + 1
                end = -len(ext) - 1
                pour = filename[start:end] if start > 0 else "P1"
                if not pour:
                    pour = "P1"
            else:
                pour = "P1"

    return FileInfo(
        filename=filename,
        extension=ext,
        file_owner=owner,
        job_number=job_number,
        drawing_number=drawing_number,
        drawing_series=drawing_series,
        revision=revision,
        pour=pour,
    )


def destination_subfolder(info: FileInfo) -> str | None:
    if info.file_type == "PTX_pdf":
        return "1. Drawings and Document Register/1.1 PTX Drawings/PDF"
    if info.file_type == "PTX_dwg":
        return "1. Drawings and Document Register/1.1 PTX Drawings/CAD"
    if info.file_type in {"PTX_xlsm", "PTX_xls", "PTX_xlsx"}:
        if not info.drawing_series:
            return None
        return f"3. BOQ & Schedule/{info.drawing_series}"
    if info.file_type == "PTX_cpt":
        return "2. Design/RAM models"
    return None
