#!/usr/bin/env python3
"""migrate_outlets_to_panels.py — Run locally on the workstation.

Reclassifies all devices with kind='outlet' to kind='panel', then removes
the 'outlet' entry from enum_value so it no longer appears in dropdowns.

Safe to re-run (idempotent — skips if already done).
"""
import sqlite3, sys

db_path = sys.argv[1] if len(sys.argv) > 1 else 'labnet.db'
con = sqlite3.connect(db_path)
cur = con.cursor()

cur.execute("SELECT id, hostname FROM device WHERE kind='outlet'")
rows = cur.fetchall()
if not rows:
    print("No outlet devices found — nothing to do.")
else:
    for dev_id, hostname in rows:
        cur.execute("UPDATE device SET kind='panel' WHERE id=?", (dev_id,))
        print(f"  reclassified: {hostname}")
    print(f"\n{len(rows)} device(s) updated to kind='panel'.")

# Remove the enum entry so 'outlet' vanishes from dropdowns
cur.execute("SELECT id FROM enum_value WHERE category='device_kind' AND value='outlet'")
row = cur.fetchone()
if row:
    cur.execute("DELETE FROM enum_value WHERE id=?", (row[0],))
    print("Removed 'outlet' from enum_value.")
else:
    print("'outlet' enum entry already gone.")

con.commit()
con.close()

# Verify
con2 = sqlite3.connect(db_path)
cur2 = con2.cursor()
cur2.execute("SELECT COUNT(*) FROM device WHERE kind='outlet'")
remaining = cur2.fetchone()[0]
cur2.execute("SELECT COUNT(*) FROM device WHERE kind='panel'")
panels = cur2.fetchone()[0]
con2.close()
print(f"\nFinal counts — outlet: {remaining}, panel: {panels}")
