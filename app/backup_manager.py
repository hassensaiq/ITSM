"""Consistent online SQLite & Fernet Vault backup manager for NetTrack.

Uses sqlite3's built-in Online Backup API (`Connection.backup`) so active WAL
transactions are cleanly captured without locking out live web requests or
corrupting the database file.
"""

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
from typing import Dict, List, Optional
import zipfile

from app.database import DATA_DIR, DATABASE_URL
from app.security import KEY_FILE

def _resolve_sqlite_path() -> Optional[Path]:
    if not DATABASE_URL.startswith("sqlite:///"):
        return None
    raw = DATABASE_URL.replace("sqlite:///", "", 1)
    p = Path(raw)
    return p if p.exists() else None


def get_backups_dir() -> Path:
    db_path = _resolve_sqlite_path()
    base = (db_path.parent / "backups") if db_path else (DATA_DIR / "backups")
    base.mkdir(parents=True, exist_ok=True)
    return base


BACKUPS_DIR = DATA_DIR / "backups"


def list_backups() -> List[Dict[str, object]]:
    """Return metadata for existing backup archives sorted newest-first."""
    bdir = get_backups_dir()
    items: List[Dict[str, object]] = []
    for p in sorted(bdir.glob("NetTrack_Backup_*.zip"), key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        items.append(
            {
                "filename": p.name,
                "size_kb": round(st.st_size / 1024.0, 1),
                "created_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                "mtime": st.st_mtime,
            }
        )
    return items


def create_backup(
    retention_count: int = 7,
    secondary_dir: Optional[str] = None,
    include_vault_key: bool = True,
) -> Dict[str, object]:
    """Create a consistent SQLite + Fernet key ZIP backup and prune old archives."""
    bdir = get_backups_dir()
    db_path = _resolve_sqlite_path()
    if not db_path:
        raise RuntimeError("SQLite database file not found for backup.")

    ts_label = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    zip_name = f"NetTrack_Backup_{ts_label}.zip"
    zip_path = bdir / zip_name
    counter = 1
    while zip_path.exists():
        zip_name = f"NetTrack_Backup_{ts_label}_{counter}.zip"
        zip_path = bdir / zip_name
        counter += 1

    # Collect quick stats & consistent snapshot via sqlite3 online backup API
    counts: Dict[str, int] = {}
    with tempfile.TemporaryDirectory(prefix="nt_bak_") as tmp_dir:
        snap_db = Path(tmp_dir) / "nettrack.db"
        src_conn = sqlite3.connect(str(db_path), timeout=15)
        dst_conn = sqlite3.connect(str(snap_db))
        try:
            src_conn.backup(dst_conn)
            for tbl in ("vlans", "devices", "tickets", "kb_articles", "device_events"):
                try:
                    counts[tbl] = int(dst_conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                except Exception:
                    counts[tbl] = 0
        finally:
            dst_conn.close()
            src_conn.close()

        manifest = {
            "app": "NetTrack",
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "database_file": db_path.name,
            "includes_vault_key": bool(include_vault_key and KEY_FILE.exists()),
            "counts": counts,
        }

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.write(snap_db, arcname="nettrack.db")
            if include_vault_key and KEY_FILE.exists():
                zf.write(KEY_FILE, arcname=".fernet.key")
            zf.writestr("backup_manifest.json", json.dumps(manifest, indent=2))

    # Optional secondary off-box copy (USB drive, secondary disk, or UNC network share)
    copied_secondary = None
    secondary_error = None
    if secondary_dir and secondary_dir.strip():
        try:
            dest_root = Path(secondary_dir.strip())
            dest_root.mkdir(parents=True, exist_ok=True)
            dest_file = dest_root / zip_name
            shutil.copy2(zip_path, dest_file)
            copied_secondary = str(dest_file)
        except Exception as exc:
            secondary_error = str(exc)

    # Prune backups beyond retention_count
    keep = max(1, min(int(retention_count or 7), 90))
    all_zips = sorted(bdir.glob("NetTrack_Backup_*.zip"), key=lambda x: x.stat().st_mtime, reverse=True)
    pruned = 0
    for old in all_zips[keep:]:
        try:
            old.unlink()
            pruned += 1
        except OSError:
            pass

    size_kb = round(zip_path.stat().st_size / 1024.0, 1)
    return {
        "filename": zip_name,
        "path": str(zip_path),
        "size_kb": size_kb,
        "counts": counts,
        "pruned": pruned,
        "copied_secondary": copied_secondary,
        "secondary_error": secondary_error,
    }


def delete_backup(filename: str) -> bool:
    """Safely delete a named backup archive inside the backups directory."""
    safe = Path(filename).name
    if safe != filename or not safe.startswith("NetTrack_Backup_") or not safe.endswith(".zip"):
        return False
    target = get_backups_dir() / safe
    if not target.exists() or not target.is_file():
        return False
    target.unlink()
    return True


def resolve_backup_file(filename: str) -> Optional[Path]:
    safe = Path(filename).name
    if safe != filename or not safe.startswith("NetTrack_Backup_") or not safe.endswith(".zip"):
        return None
    target = get_backups_dir() / safe
    return target if target.exists() and target.is_file() else None
