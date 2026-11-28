from contextlib import closing
from datetime import datetime, timezone
import sqlite3
from .contracts import rescan_ScanMark
from ..accession_log.wire import rescan_fingerprint


class rescan_ScanStore:
    """已开扫卷宗登记。开扫状态变化会改写指纹，使旧试算立即失效。"""

    def __init__(self, path):
        self.path = str(path)
        with closing(self.connect()) as connection:
            connection.execute('''CREATE TABLE IF NOT EXISTS scan_progress(
                reference TEXT PRIMARY KEY, revision INTEGER NOT NULL, units INTEGER NOT NULL,
                position INTEGER, area TEXT NOT NULL, marked_at TEXT NOT NULL)''')

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=12, isolation_level=None)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _hydrate(row):
        if row is None:
            return None
        return rescan_ScanMark(row['reference'], row['revision'], row['units'],
                               row['position'], row['area'], row['marked_at'])

    def list_marks(self):
        with closing(self.connect()) as connection:
            rows = connection.execute('SELECT * FROM scan_progress ORDER BY reference').fetchall()
        return tuple(self._hydrate(row) for row in rows)

    def mark(self, reference, revision, units, position, area):
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
            raise ValueError('签发版本须为非负整数')
        if not isinstance(units, int) or isinstance(units, bool) or units <= 0:
            raise ValueError('开扫占位分钟须为正整数')
        if position is not None and (not isinstance(position, int) or isinstance(position, bool) or position <= 0):
            raise ValueError('占位序号须为正整数')
        marked_at = datetime.now(timezone.utc).isoformat()
        with closing(self.connect()) as connection, connection:
            connection.execute('BEGIN IMMEDIATE')
            existing = self._hydrate(
                connection.execute('SELECT * FROM scan_progress WHERE reference=?', (reference,)).fetchone())
            if existing is not None:
                return existing, False
            entry = rescan_ScanMark(reference, revision, units, position, area, marked_at)
            connection.execute('INSERT INTO scan_progress VALUES (?,?,?,?,?,?)',
                               (entry.reference, entry.revision, entry.units,
                                entry.position, entry.area, entry.marked_at))
            return entry, True

    def fingerprint(self):
        return rescan_fingerprint([mark.public() for mark in self.list_marks()])
