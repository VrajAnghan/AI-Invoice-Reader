"""SQLite database connection and schema initialization."""

from pathlib import Path
import sqlite3
from typing import Iterator

from app.config import get_settings


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Create a SQLite connection with foreign keys and Row factory enabled."""
    path = db_path or get_settings().db_full_path
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path | None = None) -> None:
    """Create invoices and invoice_items tables if they do not exist."""
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vendor_name TEXT,
                invoice_number TEXT,
                invoice_date TEXT,
                gstin TEXT,
                subtotal REAL,
                gst_amount REAL,
                total_amount REAL,
                status TEXT NOT NULL,
                rejection_reason TEXT,
                validation_errors TEXT NOT NULL DEFAULT '[]',
                file_path TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(gstin, invoice_number)
            );

            CREATE TABLE IF NOT EXISTS invoice_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_id INTEGER NOT NULL,
                item_name TEXT,
                quantity REAL,
                unit_price REAL,
                item_amount REAL,
                FOREIGN KEY (invoice_id) REFERENCES invoices(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS conversations (
                conversation_id TEXT PRIMARY KEY,
                last_context_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS conversation_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                tool_calls_json TEXT,
                tool_results_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_conv_messages_conv_id
                ON conversation_messages(conversation_id, id);

            CREATE TABLE IF NOT EXISTS pending_confirmations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                action TEXT NOT NULL,
                invoice_id INTEGER NOT NULL,
                reason TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id) ON DELETE CASCADE,
                FOREIGN KEY (invoice_id) REFERENCES invoices(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_pending_conf_conv_status
                ON pending_confirmations(conversation_id, status);
            """
        )
        # Safe schema migration for existing DBs
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(invoices)").fetchall()
        }
        if "file_path" not in cols:
            conn.execute("ALTER TABLE invoices ADD COLUMN file_path TEXT")
        if "rejection_reason" not in cols:
            conn.execute("ALTER TABLE invoices ADD COLUMN rejection_reason TEXT")
        conn.commit()
    finally:
        conn.close()


def get_db() -> Iterator[sqlite3.Connection]:
    """FastAPI dependency yielding a managed SQLite connection."""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()
