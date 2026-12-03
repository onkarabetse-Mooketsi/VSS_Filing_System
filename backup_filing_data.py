import os
import sqlite3
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import filing_systemDB as db


def create_backup() -> Path:
    backup_dir_value = os.environ.get("FILING_BACKUP_DIR")
    if not backup_dir_value:
        raise RuntimeError("Set FILING_BACKUP_DIR to a separate, durable backup location.")
    if not db.DB_PATH.is_file():
        raise FileNotFoundError(f"Filing database does not exist: {db.DB_PATH}")

    backup_dir = Path(backup_dir_value).expanduser().resolve()
    if backup_dir == db.DATA_DIR or db.DATA_DIR in backup_dir.parents:
        raise ValueError("FILING_BACKUP_DIR must be outside FILING_DATA_DIR.")
    backup_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    database_snapshot = backup_dir / f".filing-{timestamp}.sqlite"
    #archive_temp = backup_dir / f".filing-backup-{timestamp}.zip.tmp"
    archive_temp = backup_dir / f".filing-backup-{timestamp}.tmp.zip"
    archive_path = backup_dir / f"filing-backup-{timestamp}.zip"

    try:
        with closing(sqlite3.connect(db.DB_PATH)) as source:
            with closing(sqlite3.connect(database_snapshot)) as snapshot:
                source.backup(snapshot)

        with zipfile.ZipFile(archive_temp, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(database_snapshot, "filing.db")
            storage = db.DATA_DIR / "storage"
            if storage.is_dir():
                for file_path in storage.rglob("*"):
                    if file_path.is_file():
                        archive.write(
                            file_path,
                            (Path("storage") / file_path.relative_to(storage)).as_posix(),
                        )

        os.replace(archive_temp, archive_path)
        return archive_path
    finally:
        database_snapshot.unlink(missing_ok=True)
        archive_temp.unlink(missing_ok=True)


if __name__ == "__main__":
    print(f"Created backup: {create_backup()}")
