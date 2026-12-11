# AUTHOR: ONKARABETSE MOOKETSI
# VSS_Filing_System DataBase

import os
from contextlib import contextmanager
import psycopg2
import streamlit as st
from psycopg2.extras import DictCursor

def get_connection():
    try:
        db_url = st.secrets["SUPABASE_DB_URL"]
    except Exception:
        db_url = os.environ.get("SUPABASE_DB_URL")

    if not db_url:
        raise ValueError("SUPABASE_DB_URL not found in secrets or environment variables.")

    return psycopg2.connect(db_url)

SCHEMA = """
CREATE TABLE IF NOT EXISTS company (
    company_id        SERIAL PRIMARY KEY,
    name              TEXT NOT NULL,
    filing_code       TEXT NOT NULL UNIQUE,
    business_activity TEXT NOT NULL,
    is_active         INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
    created_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subfolder (
    subfolder_id SERIAL PRIMARY KEY,
    code         TEXT NOT NULL UNIQUE CHECK (code BETWEEN '01' AND '16'),
    description  TEXT NOT NULL,
    sort_order   INTEGER NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS app_user (
    user_id    SERIAL PRIMARY KEY,
    full_name  TEXT NOT NULL,
    email      TEXT NOT NULL UNIQUE,
    role       TEXT NOT NULL DEFAULT 'FILER' CHECK (role IN ('ADMIN','FILER','VIEWER')),
    is_active  INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS document (
    document_id  SERIAL PRIMARY KEY,
    company_id   INTEGER NOT NULL,
    subfolder_id INTEGER NOT NULL,
    filed_by     INTEGER NOT NULL,
    title        TEXT NOT NULL,
    file_name    TEXT NOT NULL,
    file_path    TEXT NOT NULL,
    doc_date     DATE NOT NULL,
    status       TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ARCHIVED','SUPERSEDED')),
    notes        TEXT,
    created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (company_id)   REFERENCES company(company_id)   ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (subfolder_id) REFERENCES subfolder(subfolder_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    FOREIGN KEY (filed_by)     REFERENCES app_user(user_id)     ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_doc_company   ON document(company_id);
CREATE INDEX IF NOT EXISTS idx_doc_subfolder ON document(subfolder_id);
CREATE INDEX IF NOT EXISTS idx_doc_date      ON document(doc_date);
"""

COMPANIES = [
    ("Katlamelo Maintenance & Construction", "KMC", "Road maintenance and EPWP"),
    ("Valosare Security Services",           "VSS", "Security services"),
    ("Flomi Consulting",                     "FMC", "Mining and property"),
    ("Preservation Trading Enterprise",      "PTE", "Construction"),
    ("Preservation Logistics",               "PLG", "Transport and logistics"),
    ("Re Aga Bokamoso Holdings",             "RAB", "Transport"),
]

SUBFOLDERS = [
    ("01", "Corporate - Company registration, directors, resolutions and ownership", 1),
    ("02", "Compliance - SARS, CSD, B-BBEE, COIDA and industry registrations", 2),
    ("03", "Finance - Financial statements, budgets and bank statements", 3),
    ("04", "Debtors - Invoices, statements and outstanding payments", 4),
    ("05", "Creditors - Supplier invoices and payments", 5),
    ("06", "Human Resources - Employee records and employment contracts", 6),
    ("07", "Payroll - Salaries, payslips, UIF and PAYE", 7),
    ("08", "Tenders - Advertisements, submissions and awards", 8),
    ("09", "Contracts - Client and supplier agreements", 9),
    ("10", "Operations - Daily business operations", 10),
    ("11", "Assets - Asset registers and equipment", 11),
    ("12", "Health and Safety - Policies, risk assessments and incidents", 12),
    ("13", "Insurance - Policies, claims and renewals", 13),
    ("14", "Correspondence - Incoming and outgoing correspondence", 14),
    ("15", "Legal - Disputes, litigation and legal agreements", 15),
    ("16", "Archives - Completed contracts and previous financial years", 16),
]

@contextmanager
def get_conn():
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


def bootstrap():
    """
    Idempotent schema creation + seed data. Intended to be called ONCE at
    deployment, not on every page load. The app should call this only when
    FILING_BOOTSTRAP=1 is set (see app changes).
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(SCHEMA)
            cur.execute("SELECT COUNT(*) FROM company")
            if cur.fetchone()[0] == 0:
                for comp in COMPANIES:
                    cur.execute(
                        "INSERT INTO company(name,filing_code,business_activity) VALUES (%s,%s,%s)",
                        comp,
                    )
            for sub in SUBFOLDERS:
                cur.execute(
                    """
                    INSERT INTO subfolder(code, description, sort_order)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (code) DO UPDATE
                       SET description = EXCLUDED.description,
                           sort_order  = EXCLUDED.sort_order
                    """,
                    sub,
                )
            conn.commit()


# --------------------------------------------------------------------------
# Lookups
# --------------------------------------------------------------------------

def get_companies():
    with get_conn() as c:
        with c.cursor(cursor_factory=DictCursor) as cur:
            cur.execute("SELECT * FROM company WHERE is_active=1 ORDER BY filing_code")
            return cur.fetchall()


def get_subfolders():
    with get_conn() as c:
        with c.cursor(cursor_factory=DictCursor) as cur:
            cur.execute("SELECT * FROM subfolder ORDER BY sort_order")
            return cur.fetchall()


def get_users():
    with get_conn() as c:
        with c.cursor(cursor_factory=DictCursor) as cur:
            cur.execute("SELECT * FROM app_user WHERE is_active=1 ORDER BY full_name")
            return cur.fetchall()


def get_user_by_email(email: str):
    with get_conn() as c:
        with c.cursor(cursor_factory=DictCursor) as cur:
            cur.execute(
                "SELECT * FROM app_user WHERE lower(email)=%s AND is_active=1",
                (email.strip().lower(),),
            )
            return cur.fetchone()


def add_user(full_name: str, email: str, role: str = "FILER"):
    full_name = full_name.strip()
    email = email.strip().lower()
    if not full_name or not email:
        raise ValueError("full_name and email are required")
    if role not in {"ADMIN", "FILER", "VIEWER"}:
        raise ValueError("role must be ADMIN, FILER, or VIEWER")

    with get_conn() as c:
        with c.cursor() as cur:
            cur.execute(
                "INSERT INTO app_user(full_name,email,role) VALUES (%s,%s,%s) RETURNING user_id",
                (full_name, email, role),
            )
            user_id = cur.fetchone()[0]
            c.commit()
            return user_id


# --------------------------------------------------------------------------
# Versioning + insertING
# --------------------------------------------------------------------------

def next_document_version(company_id: int, subfolder_id: int, title: str, doc_date: str) -> int:
    """
    Return the next version number for a (company, subfolder, title, date)
    tuple. Returns 1 for the first filing, 2 for a re-file, etc.
    """
    with get_conn() as c:
        with c.cursor() as cur:
            cur.execute(
                """
                SELECT COALESCE(MAX(version), 0) + 1
                FROM document
                WHERE company_id=%s AND subfolder_id=%s
                  AND title=%s AND doc_date=%s
                  AND deleted_at IS NULL
                """,
                (company_id, subfolder_id, title, doc_date),
            )
            return cur.fetchone()[0]


def insert_document(
    company_id,
    subfolder_id,
    filed_by,
    title,
    file_name,
    file_path,
    doc_date,
    notes,
    *,
    version: int = 1,
    file_hash: str | None = None,
    retention_until=None,
    retention_basis: str | None = None,
):
    with get_conn() as c:
        with c.cursor() as cur:
            cur.execute(
                """
                INSERT INTO document
                    (company_id, subfolder_id, filed_by, title, file_name,
                     file_path, doc_date, notes, version, file_hash,
                     retention_until, retention_basis)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING document_id
                """,
                (company_id, subfolder_id, filed_by, title, file_name,
                 file_path, doc_date, notes, version, file_hash,
                 retention_until, retention_basis),
            )
            doc_id = cur.fetchone()[0]
            c.commit()
            return doc_id


def soft_delete_document(document_id: int, deleted_by: int) -> None:
    """Mark a document as deleted without removing the row or storage object."""
    with get_conn() as c:
        with c.cursor() as cur:
            cur.execute(
                """
                UPDATE document
                   SET deleted_at = CURRENT_TIMESTAMP,
                       deleted_by = %s,
                       status     = 'ARCHIVED',
                       updated_at = CURRENT_TIMESTAMP
                 WHERE document_id = %s
                   AND deleted_at IS NULL
                """,
                (deleted_by, document_id),
            )
            if cur.rowcount == 0:
                raise ValueError(f"document {document_id} not found or already deleted")
            c.commit()


def path_exists(file_path: str) -> bool:
    with get_conn() as c:
        with c.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM document WHERE file_path=%s AND deleted_at IS NULL",
                (file_path,),
            )
            return cur.fetchone() is not None


# --------------------------------------------------------------------------
# Register (SQL-filtered, index-backed)
# --------------------------------------------------------------------------

def fetch_register(company_code=None, subfolder_code=None, status=None, search=None):
    clauses, params = ["deleted_at IS NULL"], []

    if company_code:
        clauses.append("filing_code = %s")
        params.append(company_code)
    if subfolder_code:
        clauses.append("subfolder_code = %s")
        params.append(subfolder_code)
    if status:
        clauses.append("status = %s")
        params.append(status)
    if search:
        clauses.append("(title ILIKE %s OR file_name ILIKE %s)")
        params.extend([f"%{search}%", f"%{search}%"])

    where = "WHERE " + " AND ".join(clauses)
    sql = f"SELECT * FROM vw_document_register {where} ORDER BY doc_date DESC, document_id DESC"

    with get_conn() as c:
        with c.cursor(cursor_factory=DictCursor) as cur:
            cur.execute(sql, params)
            return cur.fetchall()