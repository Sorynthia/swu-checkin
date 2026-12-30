"""SQLite storage for login cookies and saved attendance addresses."""
from dataclasses import dataclass
from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import sqlite3
import time

import requests

from .config import ALLOWED_HOSTS


def account_digest(username: str) -> str:
    return hashlib.sha256(username.encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class SavedAddress:
    id: int
    site_id: str
    name: str
    longitude: float
    latitude: float
    radius_m: float
    is_default: bool


class Store:
    """Small local SQLite store; no credentials or raw HTTP responses are saved."""

    def __init__(self, root: Path):
        self.path = Path(root) / '.private' / 'swu.db'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.path, timeout=15)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA foreign_keys = ON')
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self):
        with self._connection() as connection:
            connection.executescript('''
                CREATE TABLE IF NOT EXISTS sessions (
                    account_hash TEXT PRIMARY KEY,
                    addresses_initialized INTEGER NOT NULL DEFAULT 0
                        CHECK(addresses_initialized IN (0, 1)),
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS cookies (
                    account_hash TEXT NOT NULL REFERENCES sessions(account_hash) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    value TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    path TEXT NOT NULL,
                    secure INTEGER NOT NULL,
                    expires INTEGER,
                    rest_json TEXT NOT NULL,
                    discard INTEGER NOT NULL,
                    PRIMARY KEY (account_hash, name, domain, path)
                );
                CREATE TABLE IF NOT EXISTS addresses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_hash TEXT NOT NULL REFERENCES sessions(account_hash) ON DELETE CASCADE,
                    site_id TEXT NOT NULL,
                    name TEXT NOT NULL CHECK(length(trim(name)) > 0),
                    longitude REAL NOT NULL,
                    latitude REAL NOT NULL,
                    radius_m REAL NOT NULL CHECK(radius_m > 0),
                    is_default INTEGER NOT NULL CHECK(is_default IN (0, 1)),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS addresses_account_idx
                    ON addresses(account_hash, id);
                CREATE UNIQUE INDEX IF NOT EXISTS addresses_default_idx
                    ON addresses(account_hash, site_id) WHERE is_default = 1;
            ''')

    @staticmethod
    def _save_cookie_rows(connection, account_hash, cookies):
        connection.execute(
            'INSERT INTO sessions(account_hash) VALUES (?) '
            'ON CONFLICT(account_hash) DO UPDATE SET updated_at=CURRENT_TIMESTAMP',
            (account_hash,))
        connection.execute('DELETE FROM cookies WHERE account_hash = ?', (account_hash,))
        for value in cookies:
            if not isinstance(value, dict):
                raise ValueError('invalid cookie')
            domain = str(value.get('domain', ''))
            if domain.lstrip('.') not in ALLOWED_HOSTS:
                continue
            expires = value.get('expires')
            if expires is not None and expires <= time.time():
                continue
            connection.execute('''
                INSERT INTO cookies(account_hash, name, value, domain, path, secure, expires, rest_json, discard)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_hash, name, domain, path) DO UPDATE SET
                    value=excluded.value, secure=excluded.secure, expires=excluded.expires,
                    rest_json=excluded.rest_json, discard=excluded.discard
            ''', (account_hash, str(value['name']), str(value['value']), domain,
                  str(value.get('path', '/')), int(bool(value.get('secure'))), value.get('expires'),
                  json.dumps(value.get('rest') or {}, ensure_ascii=False), int(bool(value.get('discard')))))

    def load_session(self, username: str, session) -> bool:
        account_hash = account_digest(username)
        with self._connection() as connection:
            rows = connection.execute(
                'SELECT * FROM cookies WHERE account_hash = ? AND (expires IS NULL OR expires > ?)',
                (account_hash, time.time())).fetchall()
        if not rows:
            return False
        try:
            for row in rows:
                cookie = requests.cookies.create_cookie(
                    name=row['name'], value=row['value'], domain=row['domain'], path=row['path'],
                    secure=bool(row['secure']), expires=row['expires'],
                    rest=json.loads(row['rest_json']), discard=bool(row['discard']))
                session.cookies.set_cookie(cookie)
            return True
        except (TypeError, ValueError, json.JSONDecodeError):
            return False

    def save_session(self, username: str, session):
        account_hash = account_digest(username)
        cookies = []
        for cookie in session.cookies:
            if cookie.domain.lstrip('.') in ALLOWED_HOSTS:
                cookies.append({
                    'name': cookie.name, 'value': cookie.value, 'domain': cookie.domain,
                    'path': cookie.path, 'secure': cookie.secure, 'expires': cookie.expires,
                    'rest': cookie._rest, 'discard': cookie.discard,
                })
        with self._connection() as connection:
            self._save_cookie_rows(connection, account_hash, cookies)

    @staticmethod
    def _address(row) -> SavedAddress:
        return SavedAddress(int(row['id']), str(row['site_id']), str(row['name']),
                            float(row['longitude']), float(row['latitude']),
                            float(row['radius_m']), bool(row['is_default']))

    def list_addresses(self, username: str) -> list[SavedAddress]:
        account_hash = account_digest(username)
        with self._connection() as connection:
            rows = connection.execute(
                'SELECT * FROM addresses WHERE account_hash = ? ORDER BY is_default DESC, id',
                (account_hash,)).fetchall()
        return [self._address(row) for row in rows]

    def sync_server_sites(self, username: str, sites):
        """Seed once; refresh centers without undoing saved names or deletions."""
        account_hash = account_digest(username)
        with self._connection() as connection:
            connection.execute('INSERT OR IGNORE INTO sessions(account_hash) VALUES (?)', (account_hash,))
            initialized = connection.execute(
                'SELECT addresses_initialized FROM sessions WHERE account_hash = ?',
                (account_hash,)).fetchone()[0]
            for site in sites:
                connection.execute('''
                    UPDATE addresses SET longitude = ?, latitude = ?, radius_m = ?,
                        updated_at = CURRENT_TIMESTAMP WHERE account_hash = ? AND site_id = ?
                ''', (site.longitude, site.latitude, site.radius, account_hash, site.id))
                if not initialized:
                    self._insert_address(connection, account_hash, site, site.name.strip() or site.id, True)
            if sites:
                connection.execute(
                    'UPDATE sessions SET addresses_initialized = 1 WHERE account_hash = ?', (account_hash,))

    @staticmethod
    def _insert_address(connection, account_hash, site, name, is_default):
        return connection.execute('''
            INSERT INTO addresses(account_hash, site_id, name, longitude, latitude, radius_m, is_default)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (account_hash, site.id, name, site.longitude, site.latitude, site.radius, int(is_default)))

    def restore_defaults(self, username: str, sites):
        account_hash = account_digest(username)
        with self._connection() as connection:
            connection.execute('INSERT OR IGNORE INTO sessions(account_hash) VALUES (?)', (account_hash,))
            connection.execute('DELETE FROM addresses WHERE account_hash = ?', (account_hash,))
            for site in sites:
                name = site.name.strip() or site.id
                self._insert_address(connection, account_hash, site, name, True)
            connection.execute(
                'UPDATE sessions SET addresses_initialized = 1 WHERE account_hash = ?', (account_hash,))

    def add_address(self, username: str, site, name: str) -> SavedAddress:
        label = name.strip()
        if not label:
            raise ValueError('地址名称不能为空。')
        account_hash = account_digest(username)
        with self._connection() as connection:
            connection.execute('INSERT OR IGNORE INTO sessions(account_hash) VALUES (?)', (account_hash,))
            cursor = self._insert_address(connection, account_hash, site, label, False)
            row = connection.execute('SELECT * FROM addresses WHERE id = ?', (cursor.lastrowid,)).fetchone()
        return self._address(row)

    def rename_address(self, username: str, address_id: int, name: str):
        label = name.strip()
        if not label:
            raise ValueError('地址名称不能为空。')
        with self._connection() as connection:
            cursor = connection.execute('''
                UPDATE addresses SET name = ?, is_default = 0, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND account_hash = ?
            ''', (label, address_id, account_digest(username)))
            if cursor.rowcount != 1:
                raise ValueError('找不到要修改的地址。')

    def delete_address(self, username: str, address_id: int):
        with self._connection() as connection:
            cursor = connection.execute(
                'DELETE FROM addresses WHERE id = ? AND account_hash = ?',
                (address_id, account_digest(username)))
            if cursor.rowcount != 1:
                raise ValueError('找不到要删除的地址。')
