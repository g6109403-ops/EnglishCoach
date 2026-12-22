"""Base de données locale SQLite (progression, vocabulaire, conversations, réglages)."""
import json
import os
import shutil
import sqlite3
import threading
from datetime import datetime, timezone

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS items(
    id TEXT PRIMARY KEY, kind TEXT, topic TEXT, format TEXT, level TEXT, source TEXT,
    payload TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS attempts(
    id INTEGER PRIMARY KEY, item_id TEXT, kind TEXT, topic TEXT, level TEXT, format TEXT,
    correct INTEGER, score REAL, user_answer TEXT, expected TEXT, prompt TEXT, feedback TEXT,
    ts TEXT, day TEXT, reviewed INTEGER DEFAULT 0, session_id INTEGER);
CREATE INDEX IF NOT EXISTS idx_attempts_kind ON attempts(kind, topic);
CREATE INDEX IF NOT EXISTS idx_attempts_day ON attempts(day);
CREATE TABLE IF NOT EXISTS cards(
    id INTEGER PRIMARY KEY, word TEXT NOT NULL, translation TEXT, ipa TEXT, pos TEXT, example TEXT,
    example_fr TEXT, synonyms TEXT, collocations TEXT, category TEXT, level TEXT, source TEXT,
    bank_id TEXT, ef REAL DEFAULT 2.5, interval REAL DEFAULT 0, reps INTEGER DEFAULT 0,
    lapses INTEGER DEFAULT 0, due TEXT, created TEXT, last_review TEXT, suspended INTEGER DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS idx_cards_word ON cards(lower(word));
CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, card_id INTEGER, grade INTEGER, ts TEXT, day TEXT);
CREATE INDEX IF NOT EXISTS idx_reviews_day ON reviews(day);
CREATE TABLE IF NOT EXISTS chat_sessions(
    id INTEGER PRIMARY KEY, title TEXT, mode TEXT, persona TEXT, topic TEXT, level TEXT,
    created TEXT, updated TEXT, summary TEXT DEFAULT '', summarized_upto INTEGER DEFAULT 0, recap TEXT,
    log_session_id INTEGER);
CREATE TABLE IF NOT EXISTS chat_messages(
    id INTEGER PRIMARY KEY, session_id INTEGER, role TEXT, content TEXT, meta TEXT, ts TEXT);
CREATE INDEX IF NOT EXISTS idx_msg_session ON chat_messages(session_id);
CREATE TABLE IF NOT EXISTS activity(day TEXT PRIMARY KEY, seconds INTEGER DEFAULT 0, xp INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions(
    id INTEGER PRIMARY KEY, kind TEXT, title TEXT, started TEXT, ended TEXT, day TEXT,
    total INTEGER DEFAULT 0, correct INTEGER DEFAULT 0, xp INTEGER DEFAULT 0, detail TEXT);
CREATE TABLE IF NOT EXISTS placements(id INTEGER PRIMARY KEY, ts TEXT, level TEXT, details TEXT);
CREATE TABLE IF NOT EXISTS level_history(id INTEGER PRIMARY KEY, ts TEXT, day TEXT, level TEXT, reason TEXT);
"""

# Schéma v2 : « Mes cours » (tables ajoutées ; les tables v1 et leurs données ne sont jamais modifiées).
SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS lessons(
    id INTEGER PRIMARY KEY, title TEXT, status TEXT, created TEXT, updated TEXT,
    analysis TEXT, goal TEXT, plan TEXT, current_step INTEGER DEFAULT 0, result TEXT, log TEXT);
CREATE TABLE IF NOT EXISTS lesson_pages(
    id INTEGER PRIMARY KEY, lesson_id INTEGER, ord INTEGER, file TEXT, mime TEXT, bytes INTEGER,
    width INTEGER, height INTEGER, name TEXT, created TEXT, analyzed INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_lesson_pages ON lesson_pages(lesson_id, ord);
CREATE INDEX IF NOT EXISTS idx_attempts_item ON attempts(item_id);
"""

EXPORT_TABLES = ["settings", "items", "attempts", "cards", "reviews", "chat_sessions", "chat_messages",
                 "activity", "sessions", "placements", "level_history", "lessons", "lesson_pages"]


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today():
    return datetime.now().date().isoformat()


class Database:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        with self.lock:
            self.conn.executescript(SCHEMA)
            self.conn.executescript(SCHEMA_V2)  # migration v1 -> v2 : uniquement des ajouts
            self.conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))
            self.conn.execute("UPDATE meta SET value=? WHERE key='schema_version' AND CAST(value AS INTEGER) < ?",
                              (str(SCHEMA_VERSION), SCHEMA_VERSION))
            self.conn.commit()

    # ---------------------------------------------------------------- helpers
    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        with self.lock:
            r = self.conn.execute(sql, args).fetchone()
            return dict(r) if r else None

    def scalar(self, sql, args=(), default=0):
        with self.lock:
            r = self.conn.execute(sql, args).fetchone()
            return r[0] if r and r[0] is not None else default

    def ex(self, sql, args=()):
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur.lastrowid

    def close(self):
        with self.lock:
            try:
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            self.conn.close()

    # ---------------------------------------------------------------- settings
    def get_setting(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        if not r:
            return default
        try:
            return json.loads(r["value"])
        except ValueError:
            return default

    def set_setting(self, key, value):
        self.ex("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value, ensure_ascii=False)))

    def all_settings(self):
        out = {}
        for r in self.q("SELECT key, value FROM settings"):
            try:
                out[r["key"]] = json.loads(r["value"])
            except ValueError:
                pass
        return out

    # ---------------------------------------------------------------- activity
    def add_activity(self, seconds=0, xp=0, day=None):
        day = day or today()
        self.ex("INSERT INTO activity(day, seconds, xp) VALUES(?, ?, ?) "
                "ON CONFLICT(day) DO UPDATE SET seconds=seconds+excluded.seconds, xp=xp+excluded.xp",
                (day, int(seconds), int(xp)))

    # ---------------------------------------------------------------- items
    def save_item(self, item_id, kind, topic, fmt, level, source, payload):
        self.ex("INSERT OR REPLACE INTO items(id, kind, topic, format, level, source, payload, created) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (item_id, kind, topic, fmt, level, source, json.dumps(payload, ensure_ascii=False), utc_now()))

    def get_item(self, item_id):
        r = self.one("SELECT * FROM items WHERE id=?", (item_id,))
        if not r:
            return None
        r["payload"] = json.loads(r["payload"])
        return r

    # ---------------------------------------------------------------- export / import / backup
    def export_all(self):
        data = {}
        for t in EXPORT_TABLES:
            data[t] = self.q(f"SELECT * FROM {t}")
        return data

    def import_all(self, data):
        if not isinstance(data, dict):
            raise ValueError("format invalide")
        with self.lock:
            cur = self.conn.cursor()
            try:
                cur.execute("BEGIN")
                for t in EXPORT_TABLES:
                    rows = data.get(t)
                    if rows is None:
                        continue
                    if not isinstance(rows, list):
                        raise ValueError(f"table {t} invalide")
                    cols = [c[1] for c in cur.execute(f"PRAGMA table_info({t})").fetchall()]
                    cur.execute(f"DELETE FROM {t}")
                    for row in rows:
                        if not isinstance(row, dict):
                            raise ValueError(f"ligne invalide dans {t}")
                        keys = [k for k in row.keys() if k in cols]
                        if not keys:
                            continue
                        cur.execute(f"INSERT INTO {t}({','.join(keys)}) VALUES({','.join('?' * len(keys))})",
                                    [row[k] for k in keys])
                cur.execute("COMMIT")
            except Exception:
                cur.execute("ROLLBACK")
                raise

    def reset_all(self):
        with self.lock:
            for t in EXPORT_TABLES:
                self.conn.execute(f"DELETE FROM {t}")
            self.conn.commit()

    def backup_to(self, dest_path):
        with self.lock:
            dest = sqlite3.connect(dest_path)
            try:
                self.conn.backup(dest)
            finally:
                dest.close()


def daily_backup(db, directory, keep=7):
    """Une sauvegarde automatique par jour, on garde les `keep` plus récentes."""
    os.makedirs(directory, exist_ok=True)
    name = f"data-{today()}.db"
    dest = os.path.join(directory, name)
    if not os.path.exists(dest):
        db.backup_to(dest)
    files = sorted(f for f in os.listdir(directory) if f.startswith("data-") and f.endswith(".db"))
    for f in files[:-keep]:
        try:
            os.remove(os.path.join(directory, f))
        except OSError:
            pass
    return dest


def copy_file(src, dst):
    shutil.copyfile(src, dst)
