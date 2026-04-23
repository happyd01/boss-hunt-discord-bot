"""
database.py — SQLite helper for Boss Timer Bot
เก็บข้อมูลเวลาฆ่าบอส, timezone ผู้เล่น
"""

import sqlite3
import os
from datetime import datetime, timezone

DB_PATH = os.path.join(os.path.dirname(__file__), "data.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    """สร้างตาราง (ถ้ายังไม่มี)"""
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS boss_kills (
            boss_id TEXT PRIMARY KEY,
            killed_at_utc TEXT NOT NULL,
            recorded_by_id INTEGER NOT NULL,
            recorded_by_name TEXT NOT NULL,
            recorded_by_tz TEXT NOT NULL DEFAULT 'TH',
            recorded_at_utc TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS user_timezones (
            user_id INTEGER PRIMARY KEY,
            timezone_key TEXT NOT NULL DEFAULT 'TH'
        );
    """)
    conn.commit()
    conn.close()


# ==================== BOSS KILLS ====================

def record_kill(boss_id: str, killed_at_utc: datetime, user_id: int, user_name: str, user_tz: str):
    """บันทึกเวลาฆ่าบอส (เก็บเป็น UTC)"""
    conn = get_connection()
    conn.execute("""
        INSERT OR REPLACE INTO boss_kills
            (boss_id, killed_at_utc, recorded_by_id, recorded_by_name, recorded_by_tz, recorded_at_utc)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        boss_id,
        killed_at_utc.isoformat(),
        user_id,
        user_name,
        user_tz,
        datetime.now(timezone.utc).isoformat()
    ))
    conn.commit()
    conn.close()


def get_kill(boss_id: str) -> dict | None:
    """ดึงข้อมูลการฆ่าบอสล่าสุด"""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM boss_kills WHERE boss_id = ?", (boss_id,)
    ).fetchone()
    conn.close()
    if row:
        return dict(row)
    return None


def get_all_kills() -> dict:
    """ดึงข้อมูลการฆ่าบอสทั้งหมด"""
    conn = get_connection()
    rows = conn.execute("SELECT * FROM boss_kills").fetchall()
    conn.close()
    return {row["boss_id"]: dict(row) for row in rows}


def reset_kill(boss_id: str):
    """ลบข้อมูลการฆ่าบอส (รีเซ็ต)"""
    conn = get_connection()
    conn.execute("DELETE FROM boss_kills WHERE boss_id = ?", (boss_id,))
    conn.commit()
    conn.close()


# ==================== USER TIMEZONES ====================

def set_user_timezone(user_id: int, tz_key: str):
    """ตั้ง timezone ของผู้เล่น"""
    conn = get_connection()
    conn.execute("""
        INSERT OR REPLACE INTO user_timezones (user_id, timezone_key)
        VALUES (?, ?)
    """, (user_id, tz_key))
    conn.commit()
    conn.close()


def get_user_timezone(user_id: int) -> str:
    """ดึง timezone ของผู้เล่น (default: TH)"""
    conn = get_connection()
    row = conn.execute(
        "SELECT timezone_key FROM user_timezones WHERE user_id = ?", (user_id,)
    ).fetchone()
    conn.close()
    if row:
        return row["timezone_key"]
    return "TH"
