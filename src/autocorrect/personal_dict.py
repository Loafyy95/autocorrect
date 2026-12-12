"""Personal dictionary with encrypted SQLite storage.

Words and corrections are stored Fernet-encrypted; a deterministic HMAC
index column keeps lookups (and the ON CONFLICT upserts) possible without
exposing the plaintext.
"""

import hashlib
import hmac
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from cryptography.fernet import Fernet

from .constants import APP_DIR, DICT_DB_NAME, DICT_KEY_FILE

# Default paths (can be overridden for testing)
_DB_PATH: Path = APP_DIR / DICT_DB_NAME
_KEY_PATH: Path = APP_DIR / DICT_KEY_FILE

_db_lock = threading.Lock()
_init_lock = threading.Lock()
_key_lock = threading.Lock()
_key_cache: Optional[bytes] = None
_init_path: Optional[str] = None


def set_db_paths(db_path: Path, key_path: Path) -> None:
    """Override database paths (for testing)."""
    global _DB_PATH, _KEY_PATH, _key_cache, _init_path
    with _db_lock:
        _DB_PATH = Path(db_path)
        _KEY_PATH = Path(key_path)
        _key_cache = None  # Force key reload
        _init_path = None  # Force schema re-init against the new file


def _get_or_create_key() -> bytes:
    """Get or create the encryption key (thread-safe, atomic write)."""
    global _key_cache
    if _key_cache is not None:
        return _key_cache

    with _key_lock:
        if _key_cache is not None:
            return _key_cache

        if _KEY_PATH.exists():
            with open(_KEY_PATH, "rb") as f:
                _key_cache = f.read()
        else:
            key = Fernet.generate_key()
            _KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
            # Temp + replace: a crash mid-write can never leave a torn key that
            # would make the whole dictionary unreadable.
            tmp = _KEY_PATH.with_name(_KEY_PATH.name + ".tmp")
            with open(tmp, "wb") as f:
                f.write(key)
            tmp.replace(_KEY_PATH)
            _key_cache = key
            # Hide the file; ACL/DPAPI hardening is the next step if this ships widely
            try:
                import ctypes
                ctypes.windll.kernel32.SetFileAttributesW(str(_KEY_PATH), 2)  # FILE_ATTRIBUTE_HIDDEN
            except Exception:
                pass

    return _key_cache


def _encrypt(data: str) -> bytes:
    """Encrypt string data."""
    return Fernet(_get_or_create_key()).encrypt(data.encode("utf-8"))


def _decrypt(data: bytes) -> str:
    """Decrypt bytes to string."""
    return Fernet(_get_or_create_key()).decrypt(data).decode("utf-8")


def _index(word: str) -> str:
    """Deterministic keyed index for encrypted values."""
    return hmac.new(_get_or_create_key(), word.encode("utf-8"), hashlib.sha256).hexdigest()


@contextmanager
def _get_connection():
    """Get a thread-safe database connection."""
    ensure_init()
    with _db_lock:
        conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()


_SCHEMA = """
    CREATE TABLE IF NOT EXISTS words (
        ix TEXT PRIMARY KEY,
        data BLOB NOT NULL,
        count INTEGER DEFAULT 1,
        lang TEXT DEFAULT 'auto',
        added_at REAL DEFAULT (strftime('%s', 'now')),
        updated_at REAL DEFAULT (strftime('%s', 'now'))
    );

    CREATE TABLE IF NOT EXISTS corrections (
        ix TEXT PRIMARY KEY,
        bad BLOB NOT NULL,
        good BLOB NOT NULL,
        count INTEGER DEFAULT 1,
        lang TEXT DEFAULT 'auto',
        added_at REAL DEFAULT (strftime('%s', 'now')),
        updated_at REAL DEFAULT (strftime('%s', 'now'))
    );

    CREATE TABLE IF NOT EXISTS metadata (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_words_count ON words(count DESC);
    CREATE INDEX IF NOT EXISTS idx_corrections_count ON corrections(count DESC);
"""


def init_db() -> None:
    """Initialize (or migrate) the personal dictionary database."""
    global _init_path
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    with _db_lock:
        conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.executescript(_SCHEMA)
            # v1 → v2 migration runs inside one transaction: a failure rolls
            # back instead of dropping the user's dictionary.
            conn.execute("BEGIN")
            migrated = _migrate_plaintext(conn)
            conn.execute(
                "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
                ("schema_version", "2")
            )
            conn.commit()
            if migrated:
                # The migration recreated the tables; restore the count indexes
                conn.execute("CREATE INDEX IF NOT EXISTS idx_words_count ON words(count DESC)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_corrections_count ON corrections(count DESC)")
                conn.commit()
        finally:
            conn.close()
    _init_path = str(_DB_PATH)


def _migrate_plaintext(conn: sqlite3.Connection) -> bool:
    """Re-encrypt a v1 plaintext dictionary in place. True if anything migrated."""
    migrated = False
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(words)").fetchall()]
    if cols and "word" in cols:
        migrated = True
        rows = conn.execute("SELECT word, count, lang, added_at, updated_at FROM words").fetchall()
        conn.execute("DROP TABLE words")
        conn.execute("""
            CREATE TABLE words (
                ix TEXT PRIMARY KEY,
                data BLOB NOT NULL,
                count INTEGER DEFAULT 1,
                lang TEXT DEFAULT 'auto',
                added_at REAL,
                updated_at REAL
            )
        """)
        for r in rows:
            word = r["word"].strip().lower()
            if not word:
                continue
            conn.execute(
                "INSERT OR REPLACE INTO words (ix, data, count, lang, added_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (_index(word), _encrypt(word), r["count"], r["lang"],
                 r["added_at"], r["updated_at"])
            )

    cols = [r["name"] for r in conn.execute("PRAGMA table_info(corrections)").fetchall()]
    if cols and "bad_word" in cols:
        migrated = True
        rows = conn.execute(
            "SELECT bad_word, good_word, count, lang, added_at, updated_at FROM corrections"
        ).fetchall()
        conn.execute("DROP TABLE corrections")
        conn.execute("""
            CREATE TABLE corrections (
                ix TEXT PRIMARY KEY,
                bad BLOB NOT NULL,
                good BLOB NOT NULL,
                count INTEGER DEFAULT 1,
                lang TEXT DEFAULT 'auto',
                added_at REAL,
                updated_at REAL
            )
        """)
        for r in rows:
            bad = r["bad_word"].strip().lower()
            if not bad:
                continue
            conn.execute(
                "INSERT OR REPLACE INTO corrections (ix, bad, good, count, lang, added_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (_index(bad), _encrypt(bad), _encrypt(r["good_word"]),
                 r["count"], r["lang"], r["added_at"], r["updated_at"])
            )
    return migrated


def ensure_init() -> None:
    """Ensure the database exists and matches the current path."""
    if _init_path == str(_DB_PATH):
        return
    with _init_lock:
        if _init_path == str(_DB_PATH):
            return
        init_db()


# ─── Words ───
def add_word(word: str, lang: str = "auto") -> None:
    """Add or increment a word in the personal dictionary."""
    word = word.strip().lower()
    if not word or len(word) < 2:
        return

    now = time.time()
    with _get_connection() as conn:
        conn.execute("""
            INSERT INTO words (ix, data, count, lang, added_at, updated_at)
            VALUES (?, ?, 1, ?, ?, ?)
            ON CONFLICT(ix) DO UPDATE SET
                count = count + 1,
                updated_at = ?
        """, (_index(word), _encrypt(word), lang, now, now, now))
        conn.commit()


def is_known_word(word: str) -> bool:
    """Check if a word is in the personal dictionary."""
    word = word.strip().lower()
    if not word:
        return False

    with _get_connection() as conn:
        row = conn.execute("SELECT 1 FROM words WHERE ix = ?", (_index(word),)).fetchone()
        return row is not None


def get_top_words(limit: int = 100, min_count: int = 2) -> List[Dict[str, Any]]:
    """Get most frequently used words."""
    with _get_connection() as conn:
        rows = conn.execute("""
            SELECT ix, data, count, lang, added_at, updated_at
            FROM words
            WHERE count >= ?
            ORDER BY count DESC
            LIMIT ?
        """, (min_count, limit)).fetchall()
    return [{
        "word": _decrypt(r["data"]),
        "count": r["count"],
        "lang": r["lang"],
        "added_at": r["added_at"],
        "updated_at": r["updated_at"],
    } for r in rows]


def search_words(query: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Search words containing query."""
    needle = query.lower()
    with _get_connection() as conn:
        rows = conn.execute("SELECT data, count, lang, added_at, updated_at FROM words").fetchall()
    matches = []
    for r in rows:
        word = _decrypt(r["data"])
        if needle in word:
            matches.append({
                "word": word,
                "count": r["count"],
                "lang": r["lang"],
                "added_at": r["added_at"],
                "updated_at": r["updated_at"],
            })
    matches.sort(key=lambda m: m["count"], reverse=True)
    return matches[:limit]


def delete_word(word: str) -> bool:
    """Delete a word from the dictionary."""
    word = word.strip().lower()
    if not word:
        return False

    with _get_connection() as conn:
        cursor = conn.execute("DELETE FROM words WHERE ix = ?", (_index(word),))
        conn.commit()
        return cursor.rowcount > 0


# ─── Corrections ───
def add_correction(bad_word: str, good_word: str, lang: str = "auto") -> None:
    """Record a correction (bad -> good)."""
    bad_word = bad_word.strip().lower()
    good_word = good_word.strip().lower()
    if not bad_word or not good_word or bad_word == good_word:
        return

    now = time.time()
    with _get_connection() as conn:
        conn.execute("""
            INSERT INTO corrections (ix, bad, good, count, lang, added_at, updated_at)
            VALUES (?, ?, ?, 1, ?, ?, ?)
            ON CONFLICT(ix) DO UPDATE SET
                good = ?,
                count = count + 1,
                updated_at = ?
        """, (_index(bad_word), _encrypt(bad_word), _encrypt(good_word),
              lang, now, now, _encrypt(good_word), now))
        conn.commit()


def get_correction(bad_word: str) -> Optional[str]:
    """Get the learned correction for a word."""
    bad_word = bad_word.strip().lower()
    if not bad_word:
        return None

    with _get_connection() as conn:
        row = conn.execute(
            "SELECT good FROM corrections WHERE ix = ?",
            (_index(bad_word),)
        ).fetchone()
    return _decrypt(row["good"]) if row else None


def get_top_corrections(limit: int = 100) -> List[Dict[str, Any]]:
    """Get most frequent corrections."""
    with _get_connection() as conn:
        rows = conn.execute("""
            SELECT bad, good, count, lang, added_at, updated_at
            FROM corrections
            ORDER BY count DESC
            LIMIT ?
        """, (limit,)).fetchall()
    return [{
        "bad_word": _decrypt(r["bad"]),
        "good_word": _decrypt(r["good"]),
        "count": r["count"],
        "lang": r["lang"],
        "added_at": r["added_at"],
        "updated_at": r["updated_at"],
    } for r in rows]


def delete_correction(bad_word: str) -> bool:
    """Delete a correction."""
    bad_word = bad_word.strip().lower()
    if not bad_word:
        return False

    with _get_connection() as conn:
        cursor = conn.execute("DELETE FROM corrections WHERE ix = ?", (_index(bad_word),))
        conn.commit()
        return cursor.rowcount > 0


# ─── Stats / import / export ───
def get_stats() -> Dict[str, Any]:
    """Get dictionary statistics."""
    with _get_connection() as conn:
        word_count = conn.execute("SELECT COUNT(*) as c FROM words").fetchone()["c"]
        correction_count = conn.execute("SELECT COUNT(*) as c FROM corrections").fetchone()["c"]
        total_words = conn.execute("SELECT SUM(count) as s FROM words").fetchone()["s"] or 0
        total_corrections = conn.execute("SELECT SUM(count) as s FROM corrections").fetchone()["s"] or 0

    return {
        "unique_words": word_count,
        "unique_corrections": correction_count,
        "total_word_occurrences": total_words,
        "total_correction_occurrences": total_corrections,
    }


def export_dictionary(filepath: Path) -> bool:
    """Export dictionary to JSON file (decrypted)."""
    try:
        import json

        words = get_top_words(limit=10000, min_count=1)
        corrections = get_top_corrections(limit=10000)

        data = {
            "version": 1,
            "exported_at": time.time(),
            "words": words,
            "corrections": corrections,
        }

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"Export failed: {e}")
        return False


def import_dictionary(filepath: Path) -> Tuple[int, int]:
    """Import dictionary from JSON file."""
    import json

    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)

    words_imported = 0
    corrections_imported = 0

    for w in data.get("words", []):
        add_word(w["word"], w.get("lang", "auto"))
        words_imported += 1

    for c in data.get("corrections", []):
        add_correction(c["bad_word"], c["good_word"], c.get("lang", "auto"))
        corrections_imported += 1

    return words_imported, corrections_imported


def vacuum() -> None:
    """Optimize database."""
    with _get_connection() as conn:
        conn.execute("VACUUM")
