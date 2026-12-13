from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  pw_hash TEXT NOT NULL,
  is_admin INTEGER NOT NULL DEFAULT 0,
  pw_ver INTEGER NOT NULL DEFAULT 1,      -- crește la schimbarea parolei: invalidează sesiunile vechi
  created_ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS accounts (       -- conturi Salus; parola e criptată (app/crypto.py)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  email TEXT NOT NULL,
  pw_enc TEXT NOT NULL,
  created_ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS thermostats (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  account_id INTEGER NOT NULL,
  dev_id TEXT NOT NULL DEFAULT '',          -- gol = descoperit automat din cont
  name TEXT NOT NULL,
  created_ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS th_meta (th_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (th_id, key));
CREATE TABLE IF NOT EXISTS readings (
  th_id INTEGER NOT NULL,
  ts INTEGER NOT NULL,           -- epoch secunde
  temp REAL NOT NULL,
  setpoint REAL NOT NULL,
  heating INTEGER NOT NULL,      -- 1 = centrala funcționează
  mode_on INTEGER NOT NULL,
  PRIMARY KEY (th_id, ts)
);
CREATE TABLE IF NOT EXISTS cycles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  th_id INTEGER NOT NULL,
  start_ts INTEGER NOT NULL,
  end_ts INTEGER                 -- NULL = în curs
);
CREATE INDEX IF NOT EXISTS idx_cycles_th ON cycles(th_id, start_ts);
CREATE TABLE IF NOT EXISTS boiler_settings (  -- temperaturile setate manual pe centrală (jurnal; aplicația nu le poate citi)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  th_id INTEGER NOT NULL,
  ts INTEGER NOT NULL,
  ch REAL,    -- tur calorifere °C
  dhw REAL    -- apă caldă menajeră °C
);
CREATE INDEX IF NOT EXISTS idx_boiler_th ON boiler_settings(th_id, ts);
CREATE TABLE IF NOT EXISTS gas_readings (   -- indexul contorului de gaz, introdus manual
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  th_id INTEGER NOT NULL,
  d TEXT NOT NULL,                          -- data citirii, YYYY-MM-DD
  idx REAL NOT NULL,                        -- indexul în mc
  reset INTEGER NOT NULL DEFAULT 0,         -- 1 = contor nou / resetat: nu se calculează consumul față de citirea dinainte
  UNIQUE (th_id, d)
);
CREATE TABLE IF NOT EXISTS tg_links (       -- conversații Telegram private legate de un utilizator (lista albă a botului)
  chat_id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  lang TEXT NOT NULL DEFAULT 'ro',
  th_id INTEGER,                            -- termostatul activ pentru comenzi (NULL = primul)
  created_ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tg_links_user ON tg_links(user_id);
CREATE TABLE IF NOT EXISTS tg_codes (       -- coduri de legare, de unică folosință; se păstrează doar hash-ul
  code_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  lang TEXT NOT NULL,
  expires_ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS user_prefs (user_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (user_id, key));
CREATE TABLE IF NOT EXISTS tg_alert_state (  -- ce alerte sunt active acum (ca să nu se trimită de două ori)
  user_id INTEGER NOT NULL,
  th_id INTEGER NOT NULL,
  kind TEXT NOT NULL,
  active INTEGER NOT NULL,
  ts INTEGER NOT NULL,
  PRIMARY KEY (user_id, th_id, kind)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);   -- doar pentru migrarea din versiunile vechi
"""


class DB:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.lock = threading.RLock()
        self._migrate_old_tables()
        self.conn.executescript(SCHEMA)

    def _migrate_old_tables(self) -> None:
        """Baza veche (un singur termostat) nu are coloana th_id: o mutăm deoparte, datele se copiază la bootstrap."""
        cols = [r["name"] for r in self.conn.execute("PRAGMA table_info(readings)")]
        if cols and "th_id" not in cols:
            self.conn.executescript("""
                DROP INDEX IF EXISTS idx_cycles_start;
                ALTER TABLE readings RENAME TO legacy_readings;
                ALTER TABLE cycles RENAME TO legacy_cycles;
            """)
            self.conn.commit()

    @contextmanager
    def cx(self):
        with self.lock:
            yield self.conn
            self.conn.commit()

    # ------------------------------------------------------------ utilizatori
    def count_users(self) -> int:
        with self.cx() as c:
            return c.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def add_user(self, email: str, pw_hash: str, is_admin: bool = False) -> int:
        with self.cx() as c:
            cur = c.execute("INSERT INTO users(email, pw_hash, is_admin, created_ts) VALUES (?,?,?,?)",
                            (email.strip(), pw_hash, int(is_admin), int(time.time())))
            return cur.lastrowid

    def user_by_email(self, email: str):
        with self.cx() as c:
            return c.execute("SELECT * FROM users WHERE email = ?", (email.strip(),)).fetchone()

    def user(self, uid: int):
        with self.cx() as c:
            return c.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()

    def users(self):
        with self.cx() as c:
            return c.execute("SELECT * FROM users ORDER BY is_admin DESC, email").fetchall()

    def count_admins(self) -> int:
        with self.cx() as c:
            return c.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1").fetchone()[0]

    def set_password(self, uid: int, pw_hash: str) -> None:
        with self.cx() as c:
            c.execute("UPDATE users SET pw_hash = ?, pw_ver = pw_ver + 1 WHERE id = ?", (pw_hash, uid))

    def set_admin(self, uid: int, is_admin: bool) -> None:
        with self.cx() as c:
            c.execute("UPDATE users SET is_admin = ? WHERE id = ?", (int(is_admin), uid))

    def delete_user(self, uid: int) -> list[int]:
        """Șterge utilizatorul, conturile Salus și termostatele lui (cu tot istoricul). Întoarce id-urile termostatelor."""
        ths = [t["id"] for t in self.thermostats(uid)]
        for t in ths:
            self.delete_thermostat(t)
        with self.cx() as c:
            c.execute("DELETE FROM accounts WHERE user_id = ?", (uid,))
            for t in ("tg_links", "tg_codes", "user_prefs", "tg_alert_state"):
                c.execute(f"DELETE FROM {t} WHERE user_id = ?", (uid,))
            c.execute("DELETE FROM users WHERE id = ?", (uid,))
        return ths

    # ------------------------------------------------------------ conturi Salus și termostate
    def add_account(self, user_id: int, email: str, pw_enc: str) -> int:
        with self.cx() as c:
            return c.execute("INSERT INTO accounts(user_id, email, pw_enc, created_ts) VALUES (?,?,?,?)",
                             (user_id, email.strip(), pw_enc, int(time.time()))).lastrowid

    def account(self, aid: int):
        with self.cx() as c:
            return c.execute("SELECT * FROM accounts WHERE id = ?", (aid,)).fetchone()

    def accounts(self, user_id: int):
        with self.cx() as c:
            return c.execute("SELECT * FROM accounts WHERE user_id = ? ORDER BY id", (user_id,)).fetchall()

    def find_account(self, user_id: int, email: str):
        with self.cx() as c:
            return c.execute("SELECT * FROM accounts WHERE user_id = ? AND email = ? COLLATE NOCASE",
                             (user_id, email.strip())).fetchone()

    def update_account_password(self, aid: int, pw_enc: str) -> None:
        with self.cx() as c:
            c.execute("UPDATE accounts SET pw_enc = ? WHERE id = ?", (pw_enc, aid))

    def add_thermostat(self, user_id: int, account_id: int, dev_id: str, name: str) -> int:
        with self.cx() as c:
            return c.execute("INSERT INTO thermostats(user_id, account_id, dev_id, name, created_ts) VALUES (?,?,?,?,?)",
                             (user_id, account_id, dev_id, name[:60], int(time.time()))).lastrowid

    def thermostat(self, tid: int):
        with self.cx() as c:
            return c.execute("SELECT * FROM thermostats WHERE id = ?", (tid,)).fetchone()

    def thermostats(self, user_id: int | None = None):
        with self.cx() as c:
            if user_id is None:
                return c.execute("SELECT * FROM thermostats ORDER BY id").fetchall()
            return c.execute("SELECT * FROM thermostats WHERE user_id = ? ORDER BY id", (user_id,)).fetchall()

    def find_thermostat(self, account_id: int, dev_id: str):
        with self.cx() as c:
            return c.execute("SELECT * FROM thermostats WHERE account_id = ? AND dev_id = ?", (account_id, dev_id)).fetchone()

    def set_dev_id(self, tid: int, dev_id: str) -> None:
        with self.cx() as c:
            c.execute("UPDATE thermostats SET dev_id = ? WHERE id = ? AND dev_id = ''", (dev_id, tid))

    def rename_thermostat(self, tid: int, name: str) -> None:
        with self.cx() as c:
            c.execute("UPDATE thermostats SET name = ? WHERE id = ?", (name[:60], tid))

    def delete_thermostat(self, tid: int) -> None:
        """Șterge termostatul și TOT istoricul lui; dacă era ultimul din contul Salus, șterge și contul (parola criptată)."""
        with self.cx() as c:
            row = c.execute("SELECT account_id FROM thermostats WHERE id = ?", (tid,)).fetchone()
            for t in ("readings", "cycles", "th_meta", "gas_readings", "tg_alert_state", "boiler_settings"):
                c.execute(f"DELETE FROM {t} WHERE th_id = ?", (tid,))
            c.execute("UPDATE tg_links SET th_id = NULL WHERE th_id = ?", (tid,))
            c.execute("DELETE FROM thermostats WHERE id = ?", (tid,))
            if row:
                left = c.execute("SELECT COUNT(*) FROM thermostats WHERE account_id = ?", (row["account_id"],)).fetchone()[0]
                if not left:
                    c.execute("DELETE FROM accounts WHERE id = ?", (row["account_id"],))

    # ------------------------------------------------------------ date per termostat
    def add_reading(self, th: int, ts: int, temp: float, setpoint: float, heating: bool, mode_on: bool) -> None:
        """Salvează citirea și ține evidența ciclurilor pornire/oprire centrală."""
        with self.cx() as c:
            c.execute("INSERT OR REPLACE INTO readings VALUES (?,?,?,?,?,?)",
                      (th, ts, temp, setpoint, int(heating), int(mode_on)))
            open_c = c.execute("SELECT id FROM cycles WHERE th_id=? AND end_ts IS NULL ORDER BY id DESC LIMIT 1", (th,)).fetchone()
            if heating and not open_c:
                c.execute("INSERT INTO cycles(th_id, start_ts) VALUES (?,?)", (th, ts))
            elif not heating and open_c:
                c.execute("UPDATE cycles SET end_ts=? WHERE id=?", (ts, open_c["id"]))

    def get_meta(self, th: int, key: str):
        with self.cx() as c:
            r = c.execute("SELECT value FROM th_meta WHERE th_id=? AND key=?", (th, key)).fetchone()
        return r["value"] if r else None

    def set_meta(self, th: int, key: str, value: str) -> None:
        with self.cx() as c:
            c.execute("INSERT OR REPLACE INTO th_meta VALUES (?,?,?)", (th, key, value))

    def last_reading(self, th: int):
        with self.cx() as c:
            return c.execute("SELECT * FROM readings WHERE th_id=? ORDER BY ts DESC LIMIT 1", (th,)).fetchone()

    def history_base(self, th: int, t_from: int, t_to: int, base: int):
        """Sume pe găleți fixe (secunde): se regrupează apoi pe găleți calendaristice, în Python."""
        base = max(60, base)
        with self.cx() as c:
            rows = c.execute(
                """SELECT (ts/?)*? AS t, SUM(temp) AS st, SUM(setpoint) AS ss, COUNT(*) AS n
                   FROM readings WHERE th_id=? AND ts BETWEEN ? AND ? GROUP BY ts/? ORDER BY t""",
                (base, base, th, t_from, t_to, base)).fetchall()
        return [dict(r) for r in rows]

    def first_ts(self, th: int):
        with self.cx() as c:
            r = c.execute("SELECT MIN(ts) AS m FROM readings WHERE th_id=?", (th,)).fetchone()
        return r["m"]

    def cycles(self, th: int, t_from: int, t_to: int):
        with self.cx() as c:
            rows = c.execute(
                """SELECT start_ts, end_ts FROM cycles
                   WHERE th_id=? AND start_ts <= ? AND (end_ts IS NULL OR end_ts >= ?) ORDER BY start_ts""",
                (th, t_to, t_from)).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------ contor de gaz
    def gas_list(self, th: int):
        with self.cx() as c:
            return [dict(r) for r in c.execute("SELECT id, d, idx, reset FROM gas_readings WHERE th_id=? ORDER BY d", (th,)).fetchall()]

    def gas_upsert(self, th: int, d: str, idx: float, reset: bool) -> None:
        with self.cx() as c:
            c.execute("INSERT INTO gas_readings(th_id, d, idx, reset) VALUES (?,?,?,?) "
                      "ON CONFLICT(th_id, d) DO UPDATE SET idx = excluded.idx, reset = excluded.reset", (th, d, idx, int(reset)))

    def gas_delete(self, th: int, rid: int) -> bool:
        with self.cx() as c:
            return c.execute("DELETE FROM gas_readings WHERE th_id=? AND id=?", (th, rid)).rowcount > 0

    # ------------------------------------------------------------ migrare din versiunea cu un singur termostat
    def import_legacy(self, th: int) -> int:
        """Copiază istoricul vechi (tabelele legacy_*) și setările (locație, copii program) în termostatul th."""
        n = 0
        with self.cx() as c:
            have = {r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "legacy_readings" in have:
                c.execute("INSERT OR IGNORE INTO readings SELECT ?, ts, temp, setpoint, heating, mode_on FROM legacy_readings", (th,))
                n = c.execute("SELECT COUNT(*) FROM readings WHERE th_id=?", (th,)).fetchone()[0]
            if "legacy_cycles" in have:
                c.execute("INSERT INTO cycles(th_id, start_ts, end_ts) SELECT ?, start_ts, end_ts FROM legacy_cycles ORDER BY id", (th,))
            for r in c.execute("SELECT key, value FROM meta").fetchall():
                c.execute("INSERT OR IGNORE INTO th_meta VALUES (?,?,?)", (th, r["key"], r["value"]))
        return n

    # ------------------------------------------------------------ Telegram
    def tg_new_code(self, code_hash: str, uid: int, lang: str, ttl: int) -> None:
        now = int(time.time())
        with self.cx() as c:
            c.execute("DELETE FROM tg_codes WHERE expires_ts < ? OR user_id = ?", (now, uid))  # un singur cod activ per utilizator
            c.execute("INSERT INTO tg_codes(code_hash, user_id, lang, expires_ts) VALUES (?,?,?,?)", (code_hash, uid, lang, now + ttl))

    def tg_use_code(self, code_hash: str):
        """Consumă codul (o singură folosință). Întoarce (user_id, lang) sau None."""
        with self.cx() as c:
            r = c.execute("SELECT user_id, lang, expires_ts FROM tg_codes WHERE code_hash = ?", (code_hash,)).fetchone()
            if not r:
                return None
            c.execute("DELETE FROM tg_codes WHERE code_hash = ?", (code_hash,))
            return (r["user_id"], r["lang"]) if r["expires_ts"] >= int(time.time()) else None

    def tg_link(self, chat_id: int, uid: int, name: str, lang: str) -> None:
        with self.cx() as c:
            c.execute("INSERT OR REPLACE INTO tg_links(chat_id, user_id, name, lang, th_id, created_ts) VALUES (?,?,?,?,NULL,?)",
                      (chat_id, uid, name[:60], lang, int(time.time())))

    def tg_chat(self, chat_id: int):
        with self.cx() as c:
            return c.execute("SELECT * FROM tg_links WHERE chat_id = ?", (chat_id,)).fetchone()

    def tg_chats(self, uid: int):
        with self.cx() as c:
            return c.execute("SELECT * FROM tg_links WHERE user_id = ? ORDER BY created_ts", (uid,)).fetchall()

    def tg_all_users(self) -> list[int]:
        with self.cx() as c:
            return [r[0] for r in c.execute("SELECT DISTINCT user_id FROM tg_links")]

    def tg_unlink(self, chat_id: int, uid: int | None = None) -> bool:
        with self.cx() as c:
            q, a = "DELETE FROM tg_links WHERE chat_id = ?", [chat_id]
            if uid is not None:
                q, a = q + " AND user_id = ?", a + [uid]
            return c.execute(q, a).rowcount > 0

    def tg_set_th(self, chat_id: int, th_id: int | None) -> None:
        with self.cx() as c:
            c.execute("UPDATE tg_links SET th_id = ? WHERE chat_id = ?", (th_id, chat_id))

    def pref(self, uid: int, key: str):
        with self.cx() as c:
            r = c.execute("SELECT value FROM user_prefs WHERE user_id = ? AND key = ?", (uid, key)).fetchone()
            return r["value"] if r else None

    def set_pref(self, uid: int, key: str, value: str) -> None:
        with self.cx() as c:
            c.execute("INSERT OR REPLACE INTO user_prefs(user_id, key, value) VALUES (?,?,?)", (uid, key, value))

    def alert_state(self, uid: int, th: int, kind: str):
        with self.cx() as c:
            return c.execute("SELECT active, ts FROM tg_alert_state WHERE user_id = ? AND th_id = ? AND kind = ?", (uid, th, kind)).fetchone()

    def set_alert_state(self, uid: int, th: int, kind: str, active: bool, ts: int | None = None) -> None:
        with self.cx() as c:
            c.execute("INSERT OR REPLACE INTO tg_alert_state(user_id, th_id, kind, active, ts) VALUES (?,?,?,?,?)",
                      (uid, th, kind, int(active), ts or int(time.time())))

    def clear_alert_kind(self, uid: int, kind: str) -> None:
        with self.cx() as c:
            c.execute("DELETE FROM tg_alert_state WHERE user_id = ? AND kind = ?", (uid, kind))

    def open_cycle_start(self, th: int):
        with self.cx() as c:
            r = c.execute("SELECT start_ts FROM cycles WHERE th_id = ? AND end_ts IS NULL ORDER BY id DESC LIMIT 1", (th,)).fetchone()
            return r["start_ts"] if r else None

    # ------------------------------------------------------------ setări centrală (manual)
    def boiler_list(self, th: int, limit: int = 30):
        with self.cx() as c:
            return [dict(r) for r in c.execute("SELECT id, ts, ch, dhw FROM boiler_settings WHERE th_id=? ORDER BY ts DESC, id DESC LIMIT ?", (th, limit)).fetchall()]

    def boiler_add(self, th: int, ts: int, ch, dhw) -> None:
        with self.cx() as c:
            c.execute("INSERT INTO boiler_settings(th_id, ts, ch, dhw) VALUES (?,?,?,?)", (th, ts, ch, dhw))

    def boiler_delete(self, th: int, rid: int) -> bool:
        with self.cx() as c:
            return c.execute("DELETE FROM boiler_settings WHERE th_id=? AND id=?", (th, rid)).rowcount > 0
