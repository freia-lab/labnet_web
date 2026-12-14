#!/usr/bin/env python3
"""migrate_cable_nr_unique.py — Run locally on the workstation.

Removes the UNIQUE constraint from link.cable_nr so both ends of a cable
can share the same cable number.

SQLite cannot DROP a constraint directly, so this recreates the table.
Safe to re-run (checks first whether the constraint is already gone).
"""
import sqlite3, sys

db_path = sys.argv[1] if len(sys.argv) > 1 else 'labnet.db'
con = sqlite3.connect(db_path)
cur = con.cursor()

# Check if UNIQUE is still present
cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='link'")
ddl = cur.fetchone()[0]
if 'cable_nr INTEGER UNIQUE' not in ddl:
    print("Constraint already removed — nothing to do.")
    con.close()
    sys.exit(0)

print("Rebuilding link table (removing UNIQUE from cable_nr)...")

con.execute("PRAGMA foreign_keys = OFF")
con.execute("BEGIN")

con.execute("""
    CREATE TABLE link_new (
        id          INTEGER PRIMARY KEY,
        cable_nr    INTEGER,
        a_iface_id  INTEGER REFERENCES iface(id),
        b_iface_id  INTEGER REFERENCES iface(id),
        status      TEXT NOT NULL DEFAULT 'up'
                    CHECK(status IN ('up','down','unknown','removed')),
        notes       TEXT,
        trunk_vlans TEXT
    )
""")
con.execute("INSERT INTO link_new SELECT id, cable_nr, a_iface_id, b_iface_id, status, notes, trunk_vlans FROM link")
con.execute("DROP TABLE link")
con.execute("ALTER TABLE link_new RENAME TO link")
con.execute("COMMIT")
con.execute("PRAGMA foreign_keys = ON")

cur.execute("SELECT COUNT(*) FROM link")
print(f"Done. {cur.fetchone()[0]} links preserved.")
con.close()
