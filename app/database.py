import os
from pathlib import Path
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import declarative_base, sessionmaker

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_DB_URL = f"sqlite:///{(DATA_DIR / 'nettrack.db').as_posix()}"
DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_DB_URL)

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args, future=True)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def ensure_schema():
    """Create tables and safely add new columns to an existing SQLite database."""
    Base.metadata.create_all(bind=engine)
    if not DATABASE_URL.startswith("sqlite"):
        return

    migrations = {
        "vlans": {
            "default_admin_user": "VARCHAR(100)",
            "default_admin_password_enc": "TEXT",
        },
        "ip_addresses": {
            "vendor": "VARCHAR(120)",
            "open_ports": "VARCHAR(120)",
        },
        "devices": {
            "vendor": "VARCHAR(120)",
            "manufacturer": "VARCHAR(120)",
            "model": "VARCHAR(120)",
            "serial_number": "VARCHAR(120)",
            "domain_workgroup": "VARCHAR(120)",
            "os_build": "VARCHAR(120)",
            "cpu_model": "VARCHAR(160)",
            "cpu_cores": "INTEGER",
            "ram_gb": "FLOAT",
            "storage_total_gb": "FLOAT",
            "storage_free_gb": "FLOAT",
            "disk_details": "TEXT",
            "logged_in_user": "VARCHAR(120)",
            "uptime": "VARCHAR(120)",
            "open_ports": "VARCHAR(120)",
            "admin_username": "VARCHAR(100)",
            "admin_password_enc": "TEXT",
            "winrm_port": "INTEGER DEFAULT 5985 NOT NULL",
            "last_scanned": "DATETIME",
            "last_scan_method": "VARCHAR(40)",
            "last_scan_error": "VARCHAR(255)",
            "installed_software": "TEXT",
            "asset_tag": "VARCHAR(60)",
            "purchase_date": "VARCHAR(40)",
            "warranty_expiry": "VARCHAR(40)",
            "printer_toner_pct": "INTEGER",
            "printer_page_count": "INTEGER",
            "switch_name": "VARCHAR(120)",
            "switch_port": "VARCHAR(80)",
            "ssl_cert_expiry": "VARCHAR(30)",
            "ssl_cert_issuer": "VARCHAR(160)",
            "tls_version": "VARCHAR(30)",
            "security_risk": "VARCHAR(20)",
            "security_findings": "TEXT",
        },
        "tickets": {
            "hardware_specs": "TEXT",
            "description": "TEXT",
            "requester": "VARCHAR(120)",
            "department": "VARCHAR(100)",
            "source": "VARCHAR(60)",
            "activity_log": "TEXT",
            "attachment_filename": "VARCHAR(255)",
            "assigned_to_id": "INTEGER",
            "assigned_at": "DATETIME",
            "manager_instructions": "TEXT",
        },
        "team_members": {
            "role_specialty": "VARCHAR(100) DEFAULT 'Desktop Support' NOT NULL",
            "email_or_ext": "VARCHAR(120)",
            "telegram_chat_id": "VARCHAR(60)",
            "is_active": "BOOLEAN DEFAULT 1 NOT NULL",
        },
    }

    with engine.begin() as conn:
        for table_name, cols in migrations.items():
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
            }
            for col_name, col_type in cols.items():
                if col_name not in existing:
                    conn.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}")
                    )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
