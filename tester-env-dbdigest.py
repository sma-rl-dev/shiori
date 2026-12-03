#!/usr/bin/env python3
"""Normalized DB digest for determinism proof.

Reads a snapshot of the seeded shiori SQLite DB (db + wal copied together from
the running container) and prints a sha256 over all rows of every table with
wall-clock columns (created_at/modified_at) and volatile order zeroed out.

Usage: db_digest.py <shiori.db>
"""
import hashlib
import sqlite3
import sys

VOLATILE = {"created_at", "modified_at", "password"}
# - created_at/modified_at: reset-time wall clock (not asserted anywhere).
# - password: bcrypt hashes use a random salt per reset; the credential itself
#   is fixed (shiori/gopher) and the hash is invisible to every assertion.


def main():
    path = sys.argv[1]
    conn = sqlite3.connect(path)
    h = hashlib.sha256()
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    for table in names:
        rows = conn.execute("SELECT * FROM %s" % table).fetchall()
        cols = [d[0] for d in conn.execute("SELECT * FROM %s LIMIT 1" % table).description]
        h.update(("TABLE %s %d rows\n" % (table, len(rows))).encode())
        for row in sorted(rows, key=repr):
            items = []
            for col, val in zip(cols, row):
                if col in VOLATILE:
                    val = "<ts>"
                items.append(repr(val))
            h.update(("\x1f".join(items) + "\n").encode())
    print("tables: %s" % ",".join(names))
    print("normalized DB digest: %s" % h.hexdigest())


if __name__ == "__main__":
    main()
