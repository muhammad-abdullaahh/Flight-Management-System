from contextlib import contextmanager
import os
import re
import sqlite3
import threading

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None


def _get_database_url():
    for key in ('DATABASE_URL', 'SUPABASE_DB_URL', 'POSTGRES_URL'):
        val = os.environ.get(key, '').strip()
        if val:
            return val
    return ''


def _translate_sqlite_to_pg(sql):
    """Translate '?' placeholders to '%s' (outside quoted literals) and SQLite idioms to PostgreSQL."""
    # Convert LIKE to case-insensitive ILIKE on PostgreSQL
    converted = re.sub(r'\bLIKE\b', 'ILIKE', sql)
    # Convert integer booleans in users/notifications inserts/updates if needed
    out = []
    in_single = False
    i = 0
    while i < len(converted):
        ch = converted[i]
        if ch == "'":
            if in_single and i + 1 < len(converted) and converted[i + 1] == "'":
                out.append("''")
                i += 2
                continue
            in_single = not in_single
            out.append(ch)
        elif ch == '?' and not in_single:
            out.append('%s')
        else:
            out.append(ch)
        i += 1
    result = ''.join(out)
    # Handle boolean comparisons in queries where SQLite used 0/1 literals
    result = re.sub(r'\bis_staff\s*=\s*1\b', 'is_staff = TRUE', result)
    result = re.sub(r'\bis_staff\s*=\s*0\b', 'is_staff = FALSE', result)
    result = re.sub(r'\bis_active\s*=\s*1\b', 'is_active = TRUE', result)
    result = re.sub(r'\bis_active\s*=\s*0\b', 'is_active = FALSE', result)
    return result


class _PgCursorWrapper:
    """Wraps a psycopg cursor to match the sqlite3 cursor interface (including '?' and lastrowid)."""

    def __init__(self, raw_cursor):
        self._cur = raw_cursor
        self.lastrowid = None

    @property
    def rowcount(self):
        return self._cur.rowcount

    def execute(self, sql, params=None):
        pg_sql = _translate_sqlite_to_pg(sql)
        stripped = pg_sql.lstrip()
        is_insert = stripped.upper().startswith('INSERT ')
        has_returning = bool(re.search(r'\bRETURNING\b', pg_sql, re.IGNORECASE))
        if is_insert and not has_returning and 'sessions' not in stripped.lower():
            pg_sql = pg_sql.rstrip().rstrip(';') + ' RETURNING id'

        if params is not None:
            # Convert Python bool-ish ints for boolean columns only when tuple has exact values?
            # PostgreSQL accepts True/False for BOOLEAN; convert 0/1 in known boolean positions via schema or casts.
            self._cur.execute(pg_sql, params)
        else:
            self._cur.execute(pg_sql)

        if is_insert and not has_returning and 'sessions' not in stripped.lower():
            row = self._cur.fetchone()
            self.lastrowid = row['id'] if row and 'id' in row else None
        return self

    def executescript(self, script):
        self._cur.execute(script)
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()


class _PgConnectionWrapper:
    def __init__(self, raw_conn):
        self._conn = raw_conn

    def cursor(self):
        return _PgCursorWrapper(self._conn.cursor())

    def execute(self, sql, params=None):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


class Database:
    """Thread-safe database manager supporting local SQLite and Supabase PostgreSQL."""

    def __init__(self, db_path=None):
        self.db_url = _get_database_url()
        self.db_path = db_path or os.environ.get('SKYBOUND_DB_PATH', 'db.sqlite3')
        self.backend = 'postgres' if self.db_url else 'sqlite'
        self._local = threading.local()
        self._init_lock = threading.RLock()
        self._write_lock = threading.RLock()
        self._schema_ready = False
        self.setup()

    def reconfigure(self, db_path=None, db_url=None):
        """Close current thread connection and switch database target (used by tests)."""
        self.close_thread_connection()
        if db_url is not None:
            self.db_url = db_url
        elif db_path is not None:
            self.db_url = ''
            self.db_path = db_path
        self.backend = 'postgres' if self.db_url else 'sqlite'
        self._schema_ready = False
        self.setup()

    def close_thread_connection(self):
        conn = getattr(self._local, 'conn', None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            self._local.conn = None
            self._local.cursor = None

    def _create_connection(self):
        if self.backend == 'postgres':
            if psycopg is None:
                raise RuntimeError("psycopg is required for PostgreSQL/Supabase connections.")
            conn_url = self.db_url
            if 'sslmode=' not in conn_url and 'localhost' not in conn_url and '127.0.0.1' not in conn_url:
                sep = '&' if '?' in conn_url else '?'
                conn_url = f"{conn_url}{sep}sslmode=require"
            raw_conn = psycopg.connect(conn_url, row_factory=dict_row, connect_timeout=10)
            return _PgConnectionWrapper(raw_conn)

        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        return conn

    @property
    def conn(self):
        conn = getattr(self._local, 'conn', None)
        if conn is None:
            conn = self._create_connection()
            self._local.conn = conn
            self._local.cursor = conn.cursor()
        elif self.backend == 'postgres':
            # Reconnect transparently if serverless/pooler closed an idle connection
            try:
                if getattr(conn._conn, 'closed', False):
                    conn = self._create_connection()
                    self._local.conn = conn
                    self._local.cursor = conn.cursor()
            except Exception:
                conn = self._create_connection()
                self._local.conn = conn
                self._local.cursor = conn.cursor()
        return conn

    @property
    def cursor(self):
        _ = self.conn
        if getattr(self._local, 'cursor', None) is None:
            self._local.cursor = self.conn.cursor()
        return self._local.cursor

    @contextmanager
    def transaction(self):
        """Atomic write transaction."""
        with self._write_lock:
            conn = self.conn
            cur = conn.cursor()
            if self.backend == 'sqlite':
                cur.execute("BEGIN IMMEDIATE")
            try:
                yield cur
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def _ensure_column_sqlite(self, cur, table, column, definition):
        cur.execute(f"PRAGMA table_info({table})")
        existing = {row['name'] for row in cur.fetchall()}
        if column not in existing:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def setup(self):
        with self._init_lock:
            if self._schema_ready:
                return
            conn = self.conn
            cur = conn.cursor()

            if self.backend == 'postgres':
                statements = [
                    '''CREATE TABLE IF NOT EXISTS users (
                        id SERIAL PRIMARY KEY,
                        username TEXT UNIQUE NOT NULL,
                        email TEXT NOT NULL,
                        password TEXT NOT NULL,
                        is_staff BOOLEAN DEFAULT FALSE,
                        full_name TEXT DEFAULT '',
                        is_active BOOLEAN DEFAULT TRUE
                    )''',
                    '''CREATE TABLE IF NOT EXISTS flights (
                        id SERIAL PRIMARY KEY,
                        flight_number TEXT UNIQUE NOT NULL,
                        origin TEXT NOT NULL,
                        destination TEXT NOT NULL,
                        departure_time TIMESTAMP NOT NULL,
                        arrival_time TIMESTAMP NOT NULL,
                        price DOUBLE PRECISION NOT NULL,
                        seats_available INTEGER NOT NULL,
                        category TEXT DEFAULT 'Domestic'
                    )''',
                    '''CREATE TABLE IF NOT EXISTS bookings (
                        id SERIAL PRIMARY KEY,
                        user_id INTEGER NOT NULL REFERENCES users(id),
                        flight_id INTEGER NOT NULL REFERENCES flights(id),
                        booking_date TIMESTAMP NOT NULL,
                        status TEXT NOT NULL,
                        seat_number TEXT DEFAULT '',
                        passenger_name TEXT DEFAULT '',
                        passenger_email TEXT DEFAULT '',
                        passport TEXT DEFAULT ''
                    )''',
                    '''CREATE TABLE IF NOT EXISTS payments (
                        id SERIAL PRIMARY KEY,
                        booking_id INTEGER NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
                        amount DOUBLE PRECISION NOT NULL,
                        method TEXT NOT NULL,
                        transaction_id TEXT UNIQUE NOT NULL,
                        status TEXT NOT NULL
                    )''',
                    '''CREATE TABLE IF NOT EXISTS notifications (
                        id SERIAL PRIMARY KEY,
                        user_id INTEGER NOT NULL REFERENCES users(id),
                        message TEXT NOT NULL,
                        is_read BOOLEAN DEFAULT FALSE,
                        created_at TIMESTAMP NOT NULL
                    )''',
                    '''CREATE TABLE IF NOT EXISTS contact_messages (
                        id SERIAL PRIMARY KEY,
                        name TEXT NOT NULL,
                        email TEXT NOT NULL,
                        subject TEXT NOT NULL,
                        message TEXT NOT NULL,
                        created_at TIMESTAMP NOT NULL
                    )''',
                    '''CREATE TABLE IF NOT EXISTS sessions (
                        session_id TEXT PRIMARY KEY,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        expires_at DOUBLE PRECISION NOT NULL,
                        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )''',
                ]
                for stmt in statements:
                    cur.execute(stmt)
                cur.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_active_seat ON bookings(flight_id, seat_number) WHERE status != 'Cancelled' AND seat_number != ''"
                )
                conn.commit()
                self._schema_ready = True
                return

            try:
                conn.execute("PRAGMA journal_mode = WAL")
            except sqlite3.Error:
                pass

            cur.executescript('''
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    email TEXT NOT NULL,
                    password TEXT NOT NULL,
                    is_staff BOOLEAN DEFAULT 0,
                    full_name TEXT DEFAULT '',
                    is_active BOOLEAN DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS flights (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    flight_number TEXT UNIQUE NOT NULL,
                    origin TEXT NOT NULL,
                    destination TEXT NOT NULL,
                    departure_time DATETIME NOT NULL,
                    arrival_time DATETIME NOT NULL,
                    price REAL NOT NULL,
                    seats_available INTEGER NOT NULL,
                    category TEXT DEFAULT 'Domestic'
                );
                CREATE TABLE IF NOT EXISTS bookings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    flight_id INTEGER NOT NULL,
                    booking_date DATETIME NOT NULL,
                    status TEXT NOT NULL,
                    seat_number TEXT DEFAULT '',
                    passenger_name TEXT DEFAULT '',
                    passenger_email TEXT DEFAULT '',
                    passport TEXT DEFAULT '',
                    FOREIGN KEY(user_id) REFERENCES users(id),
                    FOREIGN KEY(flight_id) REFERENCES flights(id)
                );
                CREATE TABLE IF NOT EXISTS payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    booking_id INTEGER NOT NULL,
                    amount REAL NOT NULL,
                    method TEXT NOT NULL,
                    transaction_id TEXT UNIQUE NOT NULL,
                    status TEXT NOT NULL,
                    FOREIGN KEY(booking_id) REFERENCES bookings(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    is_read BOOLEAN DEFAULT 0,
                    created_at DATETIME NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(id)
                );
                CREATE TABLE IF NOT EXISTS contact_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at DATETIME NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    expires_at REAL NOT NULL,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
                );
            ''')
            self._ensure_column_sqlite(cur, 'users', 'full_name', "TEXT DEFAULT ''")
            self._ensure_column_sqlite(cur, 'users', 'is_active', "BOOLEAN DEFAULT 1")
            self._ensure_column_sqlite(cur, 'bookings', 'seat_number', "TEXT DEFAULT ''")
            self._ensure_column_sqlite(cur, 'bookings', 'passenger_name', "TEXT DEFAULT ''")
            self._ensure_column_sqlite(cur, 'bookings', 'passenger_email', "TEXT DEFAULT ''")
            self._ensure_column_sqlite(cur, 'bookings', 'passport', "TEXT DEFAULT ''")
            cur.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_active_seat ON bookings(flight_id, seat_number) WHERE status != 'Cancelled' AND seat_number != ''"
            )
            conn.commit()
            self._schema_ready = True


db = Database()
