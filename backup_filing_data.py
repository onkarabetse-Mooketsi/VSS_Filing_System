# AUTHOR: ONKARABETSE MOOKETSI
# VSS_Filing_System — Production backup (Postgres + Supabase Storage)

from dotenv import load_dotenv
load_dotenv()

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.config import Config

DB_URL = os.environ["SUPABASE_DB_URL"]
SUPABASE_S3_ENDPOINT = os.environ["SUPABASE_S3_ENDPOINT"]
SUPABASE_S3_KEY = os.environ["SUPABASE_S3_KEY"]
SUPABASE_S3_SECRET = os.environ["SUPABASE_S3_SECRET"]
BUCKET = os.environ.get("FILING_BUCKET", "filing_documents")
BACKUP_DIR = Path(os.environ["FILING_BACKUP_DIR"]).expanduser().resolve()
OFFSITE_BUCKET = os.environ["FILING_OFFSITE_BUCKET"]
RETAIN_DAILY = int(os.environ.get("FILING_RETAIN_DAILY", "30"))

PG_DUMP = shutil.which("pg_dump") or r"C:\Program Files\PostgreSQL\17\bin\pg_dump.exe"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _dump_database(out_path: Path) -> None:
    cmd = [
        PG_DUMP, "--format=custom", "--no-owner", "--no-privileges",
        "--file", str(out_path), DB_URL,
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"pg_dump failed (exit {e.returncode}):\n{e.stderr}") from e


def _sync_storage(manifest: dict, dest_dir: Path) -> None:
    s3 = boto3.client(
        "s3",
        endpoint_url=SUPABASE_S3_ENDPOINT,
        aws_access_key_id=SUPABASE_S3_KEY,
        aws_secret_access_key=SUPABASE_S3_SECRET,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            local = dest_dir / key
            local.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(BUCKET, key, str(local))
            manifest["objects"][key] = {"size": obj["Size"], "sha256": _sha256(local)}


def _rotate() -> None:
    archives = sorted(BACKUP_DIR.glob("filing-backup-*"), reverse=True)
    for old in archives[RETAIN_DAILY:]:
        if old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
        else:
            old.unlink(missing_ok=True)


def create_backup() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    workdir = Path(tempfile.mkdtemp(prefix="vss-backup-"))
    try:
        dump = workdir / "filing.dump"
        _dump_database(dump)

        storage_dir = workdir / "storage"
        storage_dir.mkdir()

        manifest = {
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "database": {"file": "filing.dump", "sha256": _sha256(dump)},
            "objects": {},
        }
        _sync_storage(manifest, storage_dir)
        (workdir / "manifest.json").write_text(json.dumps(manifest, indent=2))

        archive = BACKUP_DIR / f"filing-backup-{ts}"
        archive.mkdir()
        shutil.copy2(dump, archive / "filing.dump")
        shutil.copy2(workdir / "manifest.json", archive / "manifest.json")
        shutil.copytree(storage_dir, archive / "storage", dirs_exist_ok=True)

        _rotate()
        return archive
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    path = create_backup()
    print(f"Created backup: {path}")