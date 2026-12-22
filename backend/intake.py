"""First-party pilot application inbox, separate from payment data."""
import secrets
import sqlite3
import time
from contextlib import closing


class Inbox:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS applications(
                       reference TEXT PRIMARY KEY, created INTEGER NOT NULL,
                       email TEXT NOT NULL, company TEXT NOT NULL, workflow TEXT NOT NULL)""")

    def add(self, email, company, workflow):
        reference = "FB-" + secrets.token_hex(8).upper()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO applications VALUES(?,?,?,?,?)",
                       (reference, int(time.time()), email, company, workflow))
        return reference

    def recent(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM applications ORDER BY rowid DESC LIMIT 100")]

    def remove(self, reference):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute("DELETE FROM applications WHERE reference=?", (reference,)).rowcount
