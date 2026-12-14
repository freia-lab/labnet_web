#!/usr/bin/env python3
"""import_contacts_part2_3.py — Run locally on the workstation.

Adds connections from Contacts_part2.csv, Contacts_part3.csv, Contacts_part4.csv:
  - sw-loc-1 front-port links for panels 11A, 11B, 11D
  - Cross-patch links: 11A:08↔11A:15, 11B:02↔11D:04, 11B:18↔11D:06
  - New back-port: 11D:06 ↔ outlet-30007:29
  - outlet-30000 ports 3-8 ↔ outlet-30007 ports 51-56 (rack R30007-3, FREIA bunker)
  - outlet-30007 North wall cross-patches 35↔43 … 40↔48 (rack R30007-4)
  - freia-sw4/freia-sw1 connections to room 30007 North wall and bunker rack ports

SKIPPED (conflicts or incomplete data):
  sw-loc-1:1 ↔ 11D:05       already linked to freia-sw1:8
  sw-loc-1:22 ↔ 11B:05      part2 value overridden by part3 (port 2 used instead)
  sw-loc-1:4 ↔ 11B:08       marked '?????' in Contacts_part2
  sw-loc-1:? ↔ 11A:09       port number missing in Contacts_part2
  POL90:38 ↔ 11A:10         POL90 port 38 is NC in POL90 CSV
  POL90:38 ↔ 11A:22         same conflict (and would double-claim port 38)
  11D:04 back ↔ outlet-30007:27  conflicts with 11B:07 back-link (anslutningstabell)
  11D:05 back ↔ outlet-30007:28  conflicts with 11B:08 back-link (anslutningstabell)
"""
import sqlite3, sys

if len(sys.argv) < 2:
    print("Usage: python3 import_contacts_part2_3.py labnet.db")
    sys.exit(1)

db_path = sys.argv[1]
con = sqlite3.connect(db_path)
cur = con.cursor()

def get_device_id(hostname):
    cur.execute("SELECT id FROM device WHERE hostname=?", (hostname,))
    row = cur.fetchone()
    return row[0] if row else None

def ensure_device(hostname, kind, notes=''):
    cur.execute("SELECT id FROM device WHERE hostname=?", (hostname,))
    row = cur.fetchone()
    if row:
        return row[0]
    cur.execute("INSERT INTO device (hostname, kind, notes) VALUES (?,?,?)",
                (hostname, kind, notes))
    print(f"  + device: {hostname} ({kind})")
    return cur.lastrowid

def ensure_iface(hostname, name, kind='port'):
    dev_id = get_device_id(hostname)
    if dev_id is None:
        raise RuntimeError(f"Device not found: {hostname}")
    cur.execute("SELECT id FROM iface WHERE device_id=? AND name=?", (dev_id, name))
    row = cur.fetchone()
    if row:
        return row[0]
    cur.execute("INSERT INTO iface (device_id, name, kind) VALUES (?,?,?)",
                (dev_id, name, kind))
    print(f"  + iface: {hostname}:{name}")
    return cur.lastrowid

def link_exists(iid_a, iid_b):
    cur.execute(
        "SELECT id FROM link WHERE (a_iface_id=? AND b_iface_id=?) OR (a_iface_id=? AND b_iface_id=?)",
        (iid_a, iid_b, iid_b, iid_a))
    return cur.fetchone() is not None

def ensure_link(hostname_a, port_a, hostname_b, port_b):
    iid_a = ensure_iface(hostname_a, port_a)
    iid_b = ensure_iface(hostname_b, port_b)
    if link_exists(iid_a, iid_b):
        print(f"  = exists: {hostname_a}:{port_a} <-> {hostname_b}:{port_b}")
        return
    cur.execute("INSERT INTO link (a_iface_id, b_iface_id) VALUES (?,?)", (iid_a, iid_b))
    print(f"  + link:   {hostname_a}:{port_a} <-> {hostname_b}:{port_b}")

# -- sw-loc-1 front-port links -------------------------------------------------
print("=== sw-loc-1 front-port links (Contacts_part2 + part3) ===")

# Panel 11A
ensure_link('sw-loc-1', '8',  'patch-panel-11A', '07')  # part2 row 9
ensure_link('sw-loc-1', '10', 'patch-panel-11A', '12')  # part2 row 14
ensure_link('sw-loc-1', '22', 'patch-panel-11A', '11')  # part2 row 13
ensure_link('sw-loc-1', '24', 'patch-panel-11A', '20')  # part2 row 22

# Panel 11B
ensure_link('sw-loc-1', '2',  'patch-panel-11B', '05')  # part3 row 15 (overrides part2's :22)
ensure_link('sw-loc-1', '3',  'patch-panel-11B', '03')  # part2 row 30
ensure_link('sw-loc-1', '7',  'patch-panel-11B', '16')  # part2 row 43
ensure_link('sw-loc-1', '13', 'patch-panel-11B', '09')  # part2 row 36
ensure_link('sw-loc-1', '15', 'patch-panel-11B', '11')  # part2 row 38
ensure_link('sw-loc-1', '16', 'patch-panel-11B', '07')  # part2 row 34

# Panel 11D
ensure_link('sw-loc-1', '14', 'patch-panel-11D', '02')  # part2 row 54
ensure_link('sw-loc-1', '20', 'patch-panel-11D', '03')  # part2 row 55
# 11D:05 -> sw-loc-1:1 SKIPPED: sw-loc-1:1 already linked to freia-sw1:8

# -- Cross-patch links (panel <-> panel) ----------------------------------------
print("\n=== Cross-patch links ===")
ensure_link('patch-panel-11A', '08', 'patch-panel-11A', '15')  # part2 rows 10+17
ensure_link('patch-panel-11B', '02', 'patch-panel-11D', '04')  # part2 rows 29+56
ensure_link('patch-panel-11B', '18', 'patch-panel-11D', '06')  # part2 rows 45+58

# -- New back-port link for 11D:06 ----------------------------------------------
print("\n=== Back-port link: 11D:06 <-> outlet-30007:29 ===")
ensure_link('patch-panel-11D', '06', 'outlet-30007', '29')

# -- outlet-30000 ports 3-8 <-> outlet-30007 ports 51-56 (FREIA bunker cable) --
print("\n=== outlet-30000 ports 3-8 <-> outlet-30007 ports 51-56 (rack R30007-3) ===")
for bunker_port, rack_port in [(3, 51), (4, 52), (5, 53), (6, 54), (7, 55), (8, 56)]:
    ensure_link('outlet-30000', str(bunker_port), 'outlet-30007', str(rack_port))

# -- Room 30007 North wall cross-patches 35<->43 ... 40<->48 (rack R30007-4) ---
print("\n=== Room 30007 North wall cross-patches (rack R30007-4) ===")
for a, b in [(35, 43), (36, 44), (37, 45), (38, 46), (39, 47), (40, 48)]:
    ensure_link('outlet-30007', str(a), 'outlet-30007', str(b))

# -- freia-sw connections to room 30007 (switch -> North wall outlets) ----------
print("\n=== freia-sw <-> outlet-30007 North wall connections ===")
ensure_link('freia-sw4', '19', 'outlet-30007', '35')
ensure_link('freia-sw1', '36', 'outlet-30007', '36')
ensure_link('freia-sw4', '24', 'outlet-30007', '40')

# -- freia-sw connections via FREIA bunker rack (rack R30007-3) -----------------
print("\n=== freia-sw <-> outlet-30007 bunker rack (R30007-3) connections ===")
ensure_link('freia-sw1', '44', 'outlet-30007', '52')
ensure_link('freia-sw4', '48', 'outlet-30007', '55')
ensure_link('freia-sw1', '18', 'outlet-30007', '56')

# -- Commit and report ----------------------------------------------------------
con.commit()

print("\n=== Summary ===")
cur.execute("SELECT COUNT(*) FROM device"); print(f"Devices: {cur.fetchone()[0]}")
cur.execute("SELECT COUNT(*) FROM iface");  print(f"Ifaces:  {cur.fetchone()[0]}")
cur.execute("SELECT COUNT(*) FROM link");   print(f"Links:   {cur.fetchone()[0]}")

con.close()
print("\nDone.")
