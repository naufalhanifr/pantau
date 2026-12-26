"""Backup PostgreSQL: harian lewat cron dan otomatis sebelum data bulan diganti.

Pulihkan custom dump dengan: pg_restore --clean --if-exists --no-owner --dbname="$PANTAU_DATABASE_URL" FILE.dump
"""
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict, make_conninfo

from ..config import BACKUP_DIR, BACKUP_MIN_GAP_SECONDS, DATABASE_URL

KEEP = {"harian": 7, "sebelum-ganti": 10}


def backup_db(kind: str) -> Path:
    """Buat custom-format pg_dump dengan izin file privat. Gagal (termasuk pg_dump tidak ada) = error, jadi data tidak diganti tanpa backup."""
    executable = shutil.which("pg_dump")
    if not executable:
        raise RuntimeError("pg_dump tidak ditemukan. Pasang postgresql-client di lingkungan PANTAU.")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(BACKUP_DIR, 0o700)
    # shortcut: perubahan dalam jendela ini tidak punya backup sendiri (backup terakhir memuat keadaan sebelum perubahan pertama di jendela);
    # perketat dengan menurunkan PANTAU_BACKUP_MIN_GAP_SECONDS bila perlu.
    if kind == "sebelum-ganti" and (recent := max(BACKUP_DIR.glob(f"pantau-{kind}-*.dump"), key=lambda f: f.stat().st_mtime, default=None)) \
            and time.time() - recent.stat().st_mtime < BACKUP_MIN_GAP_SECONDS:
        return recent
    target = BACKUP_DIR / f"pantau-{kind}-{datetime.now():%Y%m%d-%H%M%S-%f}.dump"
    try:
        connection = conninfo_to_dict(DATABASE_URL)
        password = connection.pop("password", None)
        safe_conninfo = make_conninfo(**connection)
        env = os.environ.copy()
        if password is not None:
            env["PGPASSWORD"] = password
        subprocess.run(
            [executable, "--format=custom", "--no-owner", "--no-acl", "--file", str(target), "--dbname", safe_conninfo],
            check=True, capture_output=True, text=True, env=env,
        )
        os.chmod(target, 0o600)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    for old in sorted(BACKUP_DIR.glob(f"pantau-{kind}-*.dump"), reverse=True)[KEEP.get(kind, 7):]:
        old.unlink()
    return target


if __name__ == "__main__":
    print(backup_db(sys.argv[1] if len(sys.argv) > 1 else "harian"))
