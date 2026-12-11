# AUTHOR: ONKARABETSE MOOKETSI
# VSS_Filing_System Naming Functions

import re
import unicodedata
from datetime import date


def sanitise(title: str, max_len: int = 40) -> str:
    if not isinstance(title, str):
        raise TypeError("title must be a string")
    if max_len < 1:
        raise ValueError("max_len must be at least 1")

    n = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    n = re.sub(r"[^A-Za-z0-9\s]", "", n)
    parts = [p for p in n.split() if p]
    joined = "".join(p[0].upper() + p[1:] if p else "" for p in parts)
    return joined[:max_len] or "Document"


def build_filename(
    filing_code: str,
    subfolder_code: str,
    title: str,
    doc_date: date,
    ext: str,
    version: int | None = None,
) -> str:
    """
    Build a canonical, filesystem-safe filename.

    version: optional integer. When supplied and > 1, a '_v{n}' suffix is
             inserted so that re-filing the same title on the same date does
             not collide in Supabase Storage.
    """
    if not isinstance(filing_code, str) or not filing_code.strip():
        raise ValueError("filing_code is required")
    if not isinstance(subfolder_code, str) or not subfolder_code.strip():
        raise ValueError("subfolder_code is required")
    if not isinstance(ext, str):
        raise TypeError("ext must be a string")

    filing_code = re.sub(r"[^A-Za-z0-9_-]", "", filing_code.strip())
    subfolder_code = re.sub(r"[^A-Za-z0-9_-]", "", subfolder_code.strip())
    if not filing_code:
        raise ValueError("filing_code contains no valid characters")
    if not subfolder_code:
        raise ValueError("subfolder_code contains no valid characters")

    if isinstance(doc_date, date):
        date_text = doc_date.isoformat()
    elif isinstance(doc_date, str):
        date_text = doc_date.strip()
        try:
            date_text = date.fromisoformat(date_text).isoformat()
        except ValueError as exc:
            raise ValueError("doc_date must be an ISO date in YYYY-MM-DD format") from exc
    else:
        raise TypeError("doc_date must be a date or ISO date string")

    extension = re.sub(r"[^A-Za-z0-9]", "", ext.lower().lstrip("."))
    if not extension:
        extension = "bin"

    stem = f"{filing_code}_{subfolder_code}_{sanitise(title)}_{date_text}"
    if version is not None:
        if not isinstance(version, int) or version < 1:
            raise ValueError("version must be a positive integer when supplied")
        if version > 1:
            stem = f"{stem}_v{version}"

    return f"{stem}.{extension}"