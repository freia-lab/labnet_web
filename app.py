#!/usr/bin/env python3
"""
FREIA labnet – Flask web interface
Run:  python app.py
      LABNET_PATH=/path/to/labnet.db python app.py
"""
import os
import sqlite3
import logging
import collections
from pathlib import Path
from flask import Flask, render_template, request, redirect, url_for, flash, g
from flask_login import LoginManager, UserMixin, login_user, logout_user, current_user
from werkzeug.security import check_password_hash

# ── Config ────────────────────────────────────────────────────────────────────
BASE_DIR   = Path(__file__).parent
LABNET_PATH = os.environ.get('LABNET_PATH', str(BASE_DIR / 'labnet.db'))

app = Flask(__name__)
app.secret_key = os.environ.get('LABNET_SECRET', 'freia-labnet-dev-secret')

# ── Debug login log ───────────────────────────────────────────────────────────
_login_log = collections.deque(maxlen=50)   # last 50 login attempts, in memory

logging.basicConfig(level=logging.INFO,
    format='%(asctime)s [labnet] %(levelname)s %(message)s')
_log = logging.getLogger('labnet')

# ── Auth ──────────────────────────────────────────────────────────────────────
# Set LABNET_USER and LABNET_PASS_HASH to enable authentication.
# Generate a hash:  python3 gen_password_hash.py
# Leave LABNET_PASS_HASH unset (or empty) to run without auth (dev mode).
_AUTH_USER  = os.environ.get('LABNET_USER', 'admin')
_AUTH_HASH  = os.environ.get('LABNET_PASS_HASH', '')

login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Please log in to make changes.'
login_manager.login_message_category = 'warning'

class _User(UserMixin):
    def __init__(self, uid): self.id = uid

@login_manager.user_loader
def _load_user(uid):
    return _User(uid) if uid == _AUTH_USER else None


@app.template_filter('cable_select')
def cable_select_filter(nr):
    """Strip leading project digit from cable number for cable DB select= param.
    7907 → 907, so URL becomes ...proj=7&select=907"""
    s = str(nr)
    return s[1:] if s.startswith('7') else s

@app.template_filter('cable_fmt')
def cable_fmt_filter(nr):
    """Display cable number with hyphen label: 7905 -> 7-905"""
    s = str(nr)
    return s[0] + '-' + s[1:] if len(s) > 1 and s.startswith('7') else s

@app.before_request
def _require_login_for_writes():
    """Block all POST/DELETE writes when auth is configured and user is not logged in."""
    if not _AUTH_HASH:
        return                            # no password set → open (dev mode)
    if request.endpoint in ('login', 'logout', 'static'):
        return
    if request.method == 'POST' and not current_user.is_authenticated:
        _log.warning('BLOCKED unauthenticated POST to %s from %s (UA: %s)',
            request.path, request.remote_addr,
            request.headers.get('User-Agent', '?'))
        flash('Please log in to make changes.', 'warning')
        return redirect(url_for('login'))

def get_enum(category):
    """Read enum values from DB, falling back to hardcoded defaults if table missing."""
    try:
        rows = query("SELECT value FROM enum_value WHERE category=? ORDER BY value", (category,))
        return [r['value'] for r in rows]
    except Exception:
        return []

def device_kinds():    return get_enum('device_kind')
def device_statuses(): return get_enum('device_status')
IFACE_KINDS = ['nic', 'port', 'bond', 'vlan', 'lo', 'other']

# ── DB helpers ────────────────────────────────────────────────────────────────
def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(LABNET_PATH)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
    return db

@app.teardown_appcontext
def close_db(exc):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rv = cur.fetchall()
    return (rv[0] if rv else None) if one else rv

def execute(sql, args=()):
    db = get_db()
    db.execute(sql, args)
    db.commit()

# ── Routes ────────────────────────────────────────────────────────────────────

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        ua      = request.headers.get('User-Agent', '?')
        ip      = request.remote_addr
        cookie  = request.cookies.get('session', '(none)')[:16]
        _log.info('LOGIN attempt: user=%r ip=%s ua=%s cookie_prefix=%s',
                  username, ip, ua, cookie)
        hash_ok = bool(_AUTH_HASH)
        user_ok = (username == _AUTH_USER)
        pw_ok   = hash_ok and check_password_hash(_AUTH_HASH, password)
        entry = {
            'ip': ip, 'ua': ua, 'username': username,
            'user_ok': user_ok, 'hash_set': hash_ok, 'pw_ok': pw_ok,
            'cookie': cookie,
        }
        if user_ok and pw_ok:
            login_user(_User(username), remember=True)
            entry['result'] = 'SUCCESS'
            _login_log.appendleft(entry)
            _log.info('LOGIN success: user=%r ip=%s ua=%s', username, ip, ua)
            flash('Logged in.', 'success')
            nxt = request.args.get('next', '')
            # Avoid open redirect: only allow relative paths
            if nxt and nxt.startswith('/') and not nxt.startswith('//'):
                return redirect(nxt)
            return redirect(url_for('index'))
        entry['result'] = 'FAIL (user_ok=%s hash_set=%s pw_ok=%s)' % (user_ok, hash_ok, pw_ok)
        _login_log.appendleft(entry)
        _log.warning('LOGIN failed: user=%r ip=%s ua=%s user_ok=%s pw_ok=%s',
                     username, ip, ua, user_ok, pw_ok)
        flash('Invalid username or password.', 'danger')
    return render_template('login.html', auth_enabled=bool(_AUTH_HASH))

@app.route('/logout', methods=['POST'])
def logout():
    logout_user()
    flash('Logged out.', 'success')
    return redirect(url_for('index'))

@app.route('/')
def index():
    counts = {r['kind']: r['cnt'] for r in query(
        "SELECT kind, COUNT(*) as cnt FROM device GROUP BY kind ORDER BY cnt DESC")}
    totals = query(
        "SELECT COUNT(*) as devices FROM device")[0]['devices']
    ifaces  = query("SELECT COUNT(*) as n FROM iface")[0]['n']
    links   = query("SELECT COUNT(*) as n FROM link")[0]['n']
    switches = query(
        "SELECT hostname FROM device WHERE kind='switch' ORDER BY hostname")
    return render_template('index.html',
        counts=counts, totals=totals, ifaces=ifaces, links=links,
        switches=switches)


@app.route('/devices')
def devices():
    kind   = request.args.get('kind', '')
    status = request.args.get('status', 'active')
    q      = request.args.get('q', '').strip()

    sql = """
        SELECT d.id, d.hostname, d.kind, d.status, d.purpose,
               l.name as location,
               (SELECT i.ip FROM iface i WHERE i.device_id=d.id AND i.ip IS NOT NULL AND i.ip != ''
                ORDER BY i.kind='nic' DESC, i.id LIMIT 1) as ip
        FROM device d LEFT JOIN location l ON l.id = d.location_id
        WHERE 1=1
    """
    args = []
    if kind:
        sql += " AND d.kind = ?"; args.append(kind)
    if status:
        sql += " AND d.status = ?"; args.append(status)
    if q:
        sql += """ AND (d.hostname LIKE ? OR d.purpose LIKE ? OR d.notes LIKE ?
                       OR EXISTS (SELECT 1 FROM iface WHERE device_id=d.id AND ip LIKE ?)
                       OR EXISTS (SELECT 1 FROM iface WHERE device_id=d.id AND mac LIKE ?))"""
        args += [f'%{q}%', f'%{q}%', f'%{q}%', f'%{q}%', f'%{q}%']
    sql += " ORDER BY LOWER(d.hostname)"

    devs = query(sql, args)
    return render_template('devices.html', devices=devs,
        kinds=device_kinds(), statuses=device_statuses(),
        sel_kind=kind, sel_status=status, q=q)


@app.route('/device/<int:dev_id>')
def device(dev_id):
    dev = query(
        "SELECT d.*, l.name as location_name FROM device d "
        "LEFT JOIN location l ON l.id=d.location_id WHERE d.id=?",
        (dev_id,), one=True)
    if not dev:
        flash('Device not found', 'danger')
        return redirect(url_for('devices'))

    ifaces = query(
        "SELECT i.*, v.vid, v.name as vlan_name FROM iface i "
        "LEFT JOIN vlan v ON v.id=i.vlan_id WHERE i.device_id=?"
        " ORDER BY CAST(i.name AS INTEGER), i.name",
        (dev_id,))

    # For each iface, find ALL its links (patch panel ports can have two)
    links = {}
    for iface in ifaces:
        lnks = query("""
            SELECT l.id as link_id, l.cable_nr, l.status, cr.type as cable_type,
                   CASE WHEN l.a_iface_id=? THEN l.b_iface_id ELSE l.a_iface_id END as remote_iface_id
            FROM link l LEFT JOIN cable_ref cr ON cr.nr=l.cable_nr
            WHERE l.a_iface_id=? OR l.b_iface_id=?
        """, (iface['id'], iface['id'], iface['id']))
        if lnks:
            items = []
            for lnk in lnks:
                remote = query(
                    "SELECT i.name, d.hostname, d.id as dev_id FROM iface i "
                    "JOIN device d ON d.id=i.device_id WHERE i.id=?",
                    (lnk['remote_iface_id'],), one=True)
                items.append({'link': lnk, 'remote': remote})
            links[iface['id']] = items

    # Services running on this device
    dev_services = query("""
        SELECT ds.id, s.name, s.category, ds.role, ds.notes
        FROM device_service ds JOIN service s ON s.id=ds.service_id
        WHERE ds.device_id=? ORDER BY s.category, s.name
    """, (dev_id,))
    all_services = query("SELECT id, name, category FROM service ORDER BY category, name")
    assigned_ids = {r['id'] for r in dev_services}
    avail_services = [s for s in all_services if s['id'] not in assigned_ids]

    # VM relationships
    vm_host = None
    if dev['vm_host_id']:
        vm_host = query("SELECT id, hostname FROM device WHERE id=?",
                        (dev['vm_host_id'],), one=True)
    hosted_vms = query(
        "SELECT id, hostname FROM device WHERE vm_host_id=? ORDER BY hostname",
        (dev_id,))

    locations = query("SELECT id, name, building, rack FROM location ORDER BY name")
    vlans     = query("SELECT id, vid, name FROM vlan ORDER BY vid")
    all_devs  = query("SELECT id, hostname FROM device ORDER BY hostname")
    return render_template('device.html', dev=dev, ifaces=ifaces, links=links,
        kinds=device_kinds(), statuses=device_statuses(), iface_kinds=IFACE_KINDS,
        locations=locations, vlans=vlans, all_devs=all_devs,
        dev_services=dev_services, avail_services=avail_services,
        vm_host=vm_host, hosted_vms=hosted_vms)


@app.route('/device/<int:dev_id>/edit', methods=['POST'])
def device_edit(dev_id):
    hostname     = request.form['hostname'].strip()
    kind         = request.form['kind']
    status       = request.form['status']
    purpose      = request.form.get('purpose', '').strip()
    notes        = request.form.get('notes', '').strip()
    location_id  = request.form.get('location_id', '').strip() or None
    new_loc_name = request.form.get('new_location_name', '').strip()
    vm_host_id   = request.form.get('vm_host_id', '').strip() or None

    try:
        db = get_db()
        # Create a new location on-the-fly if a name was typed
        if new_loc_name:
            cur = db.execute(
                "INSERT INTO location (name) VALUES (?)", (new_loc_name,))
            db.commit()
            location_id = cur.lastrowid
        elif location_id:
            location_id = int(location_id)
        else:
            location_id = None

        if vm_host_id:
            vm_host_id = int(vm_host_id)

        db.execute(
            """UPDATE device SET hostname=?, kind=?, status=?, purpose=?, notes=?,
               location_id=?, vm_host_id=? WHERE id=?""",
            (hostname or None, kind, status, purpose or None, notes or None,
             location_id, vm_host_id, dev_id))
        db.commit()
        flash('Device updated.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('device', dev_id=dev_id))


@app.route('/device/new', methods=['POST'])
def device_new():
    hostname = request.form.get('hostname', '').strip()
    kind     = request.form.get('kind', 'pc')
    status   = request.form.get('status', 'active')
    purpose  = request.form.get('purpose', '').strip() or None
    notes    = request.form.get('notes', '').strip() or None
    if not hostname:
        flash('Hostname is required.', 'danger')
        return redirect(url_for('devices'))
    try:
        db = get_db()
        cur = db.execute(
            "INSERT INTO device (hostname, kind, status, purpose, notes) VALUES (?,?,?,?,?)",
            (hostname, kind, status, purpose, notes))
        db.commit()
        new_id = cur.lastrowid
        flash(f'Device "{hostname}" created.', 'success')
        return redirect(url_for('device', dev_id=new_id))
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('devices'))


@app.route('/device/<int:dev_id>/delete', methods=['POST'])
def device_delete(dev_id):
    dev = query("SELECT hostname FROM device WHERE id=?", (dev_id,), one=True)
    if not dev:
        flash('Device not found.', 'danger')
        return redirect(url_for('devices'))
    # Safety: refuse if any interface has an active link
    linked = query("""
        SELECT COUNT(*) as n FROM link l
        WHERE l.a_iface_id IN (SELECT id FROM iface WHERE device_id=?)
           OR l.b_iface_id IN (SELECT id FROM iface WHERE device_id=?)
    """, (dev_id, dev_id), one=True)
    if linked and linked['n'] > 0:
        flash(f'Cannot delete "{dev["hostname"]}": it has {linked["n"]} active link(s). '
              'Remove the links first.', 'danger')
        return redirect(url_for('device', dev_id=dev_id))
    try:
        db = get_db()
        db.execute("DELETE FROM iface WHERE device_id=?", (dev_id,))
        db.execute("DELETE FROM device WHERE id=?", (dev_id,))
        db.commit()
        flash(f'Device "{dev["hostname"]}" deleted.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('device', dev_id=dev_id))
    return redirect(url_for('devices'))


@app.route('/iface/<int:iface_id>/edit', methods=['POST'])
def iface_edit(iface_id):
    dev_id   = int(request.form['dev_id'])
    name     = request.form.get('name', '').strip() or None
    mac      = request.form.get('mac', '').strip() or None
    ip       = request.form.get('ip', '').strip() or None
    notes    = request.form.get('notes', '').strip() or None
    vlan_id  = request.form.get('vlan_id', '').strip() or None
    mode     = request.form.get('mode', 'access').strip() or 'access'
    ip_mode  = request.form.get('ip_mode', 'static').strip() or 'static'
    if vlan_id:
        vlan_id = int(vlan_id)

    try:
        execute("UPDATE iface SET name=COALESCE(?,name), mac=?, ip=?, notes=?, vlan_id=?, mode=?, ip_mode=? WHERE id=?",
                (name, mac, ip, notes, vlan_id, mode, ip_mode, iface_id))
        flash('Interface updated.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('device', dev_id=dev_id))


@app.route('/device/<int:dev_id>/iface/new', methods=['POST'])
def iface_new(dev_id):
    name    = request.form.get('name', '').strip()
    kind    = request.form.get('kind', 'nic')
    ip      = request.form.get('ip', '').strip() or None
    ip_mode = request.form.get('ip_mode', 'static').strip() or 'static'
    mac     = request.form.get('mac', '').strip() or None
    notes   = request.form.get('notes', '').strip() or None
    if not name:
        flash('Interface name is required.', 'danger')
        return redirect(url_for('device', dev_id=dev_id))
    try:
        execute("INSERT INTO iface (device_id, name, kind, ip, ip_mode, mac, notes) VALUES (?,?,?,?,?,?,?)",
                (dev_id, name, kind, ip, ip_mode, mac, notes))
        flash(f'Interface "{name}" added.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('device', dev_id=dev_id))


@app.route('/iface/<int:iface_id>/delete', methods=['POST'])
def iface_delete(iface_id):
    dev_id = int(request.form['dev_id'])
    iface  = query("SELECT name FROM iface WHERE id=?", (iface_id,), one=True)
    if not iface:
        flash('Interface not found.', 'danger')
        return redirect(url_for('device', dev_id=dev_id))
    linked = query(
        "SELECT COUNT(*) as n FROM link WHERE a_iface_id=? OR b_iface_id=?",
        (iface_id, iface_id), one=True)
    if linked and linked['n'] > 0:
        flash(f'Cannot delete "{iface["name"]}": it has an active link. Remove the link first.', 'danger')
        return redirect(url_for('device', dev_id=dev_id))
    try:
        execute("DELETE FROM iface WHERE id=?", (iface_id,))
        flash(f'Interface "{iface["name"]}" deleted.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('device', dev_id=dev_id))


@app.route('/switch/<hostname>')
def switch_map(hostname):
    dev = query(
        "SELECT * FROM device WHERE hostname=?", (hostname,), one=True)
    if not dev:
        dev = query(
            "SELECT * FROM device WHERE hostname LIKE ? AND kind='switch' LIMIT 1",
            (f'%{hostname}%',), one=True)
    if not dev:
        flash(f'Switch "{hostname}" not found', 'danger')
        return redirect(url_for('index'))

    # Ports with VLAN assignment
    ports = query("""
        SELECT i.id, i.name, i.notes, i.mode, i.vlan_id,
               v.vid, v.name as vlan_name
        FROM iface i
        LEFT JOIN vlan v ON v.id = i.vlan_id
        WHERE i.device_id=? AND i.kind='port'
        ORDER BY CAST(i.name AS INTEGER)
    """, (dev['id'],))

    # All links for this switch's ports (may be >1 per port)
    links_raw = query("""
        SELECT i.id as iface_id,
               l.id as link_id, l.cable_nr, l.status as link_status, l.trunk_vlans,
               ri.name as remote_port, rd.hostname as remote_host,
               rd.id as remote_dev_id, rd.kind as remote_kind
        FROM iface i
        JOIN link l ON (l.a_iface_id=i.id OR l.b_iface_id=i.id)
        JOIN iface ri ON ri.id = CASE
            WHEN l.a_iface_id=i.id THEN l.b_iface_id ELSE l.a_iface_id END
        JOIN device rd ON rd.id = ri.device_id
        WHERE i.device_id=? AND i.kind='port'
        ORDER BY CAST(i.name AS INTEGER), l.id
    """, (dev['id'],))

    from collections import defaultdict
    port_links = defaultdict(list)
    for lnk in links_raw:
        port_links[lnk['iface_id']].append(lnk)

    total = len(ports)
    used  = sum(1 for p in ports if port_links[p['id']])
    free  = total - used

    return render_template('switch.html', dev=dev, ports=ports,
        port_links=port_links, total=total, used=used, free=free)


@app.route('/trace/<hostname>')
def trace(hostname):
    dev = query(
        "SELECT id, hostname FROM device WHERE hostname LIKE ? LIMIT 1",
        (f'%{hostname}%',), one=True)
    if not dev:
        flash(f'Device "{hostname}" not found', 'danger')
        return redirect(url_for('devices'))

    all_nics = query(
        "SELECT id, name FROM iface WHERE device_id=? AND kind='nic' ORDER BY name",
        (dev['id'],))
    if not all_nics:
        flash(f'{hostname} has no NIC interface', 'warning')
        return redirect(url_for('device', dev_id=dev['id']))

    # Allow caller to pick which NIC via ?iface_id=
    try:
        sel_id = int(request.args.get('iface_id', all_nics[0]['id']))
    except (TypeError, ValueError):
        sel_id = all_nics[0]['id']
    nic = next((n for n in all_nics if n['id'] == sel_id), all_nics[0])

    hops = query("""
        WITH RECURSIVE path(cur_iface, depth, device_name, dev_id,
                            iface_name, cable_nr, cable_type, visited) AS (
            SELECT i.id, 0, d.hostname, d.id, i.name, NULL, NULL,
                   ',' || i.id || ','
            FROM iface i JOIN device d ON d.id=i.device_id WHERE i.id=?
            UNION ALL
            SELECT
                CASE WHEN l.a_iface_id=p.cur_iface THEN l.b_iface_id ELSE l.a_iface_id END,
                p.depth+1, d2.hostname, d2.id, i2.name, l.cable_nr, cr.type,
                p.visited || CASE WHEN l.a_iface_id=p.cur_iface
                    THEN l.b_iface_id ELSE l.a_iface_id END || ','
            FROM path p
            JOIN link l ON (l.a_iface_id=p.cur_iface OR l.b_iface_id=p.cur_iface)
                AND l.status != 'removed'
            JOIN iface i2 ON i2.id=CASE
                WHEN l.a_iface_id=p.cur_iface THEN l.b_iface_id ELSE l.a_iface_id END
            JOIN device d2 ON d2.id=i2.device_id
            LEFT JOIN cable_ref cr ON cr.nr=l.cable_nr
            WHERE p.depth < 15
              AND p.visited NOT LIKE '%,' || CASE
                WHEN l.a_iface_id=p.cur_iface THEN l.b_iface_id ELSE l.a_iface_id END || ',%'
        )
        SELECT depth, device_name, dev_id, iface_name, cable_nr, cable_type
        FROM path ORDER BY depth
    """, (nic['id'],))

    return render_template('trace.html', hostname=dev['hostname'],
                           all_nics=all_nics, selected_nic=nic, hops=hops)


@app.route('/iface/<int:iface_id>/link/set', methods=['POST'])
def iface_link_set(iface_id):
    dev_id          = int(request.form['dev_id'])
    remote_hostname = request.form.get('remote_hostname', '').strip()
    remote_port     = request.form.get('remote_port', '').strip()
    cable_nr        = request.form.get('cable_nr', '').strip() or None

    if not remote_hostname or not remote_port:
        flash('Remote device and port are required.', 'danger')
        return redirect(url_for('device', dev_id=dev_id))

    remote_dev = query("SELECT id FROM device WHERE hostname=?", (remote_hostname,), one=True)
    if not remote_dev:
        flash(f'Device "{remote_hostname}" not found.', 'danger')
        return redirect(url_for('device', dev_id=dev_id))

    remote_iface = query(
        "SELECT id FROM iface WHERE device_id=? AND name=?",
        (remote_dev['id'], remote_port), one=True)
    if not remote_iface:
        flash(f'Port "{remote_port}" not found on {remote_hostname}.', 'danger')
        return redirect(url_for('device', dev_id=dev_id))

    a, b = iface_id, remote_iface['id']
    existing = query(
        "SELECT id FROM link WHERE (a_iface_id=? AND b_iface_id=?) OR (a_iface_id=? AND b_iface_id=?)",
        (a, b, b, a), one=True)
    if existing:
        flash('Link already exists between these ports.', 'warning')
        return redirect(url_for('device', dev_id=dev_id))

    execute("INSERT INTO link (a_iface_id, b_iface_id, cable_nr) VALUES (?,?,?)",
            (a, b, cable_nr))
    flash(f'Linked to {remote_hostname}:{remote_port}.', 'success')
    return redirect(url_for('device', dev_id=dev_id))


@app.route('/iface/<int:iface_id>/link/delete', methods=['POST'])
def iface_link_delete(iface_id):
    dev_id = int(request.form['dev_id'])
    link_id = request.form.get('link_id', type=int)
    if link_id:
        # Remove only the specific link (safe: also checks iface ownership)
        execute("DELETE FROM link WHERE id=? AND (a_iface_id=? OR b_iface_id=?)",
                (link_id, iface_id, iface_id))
    else:
        execute("DELETE FROM link WHERE a_iface_id=? OR b_iface_id=?", (iface_id, iface_id))
    flash('Link removed.', 'success')
    return redirect(url_for('device', dev_id=dev_id))



@app.route('/link/<int:link_id>/edit', methods=['POST'])
def link_edit(link_id):
    cable_nr     = request.form.get('cable_nr', '').strip() or None
    cable_type   = request.form.get('cable_type', '').strip() or None
    status       = request.form.get('status', '').strip() or None
    notes        = request.form.get('notes', '').strip() or None
    trunk_vlans  = request.form.get('trunk_vlans', '').strip() or None

    # Convert cable_nr to int if provided
    if cable_nr:
        try:
            cable_nr = int(cable_nr)
        except ValueError:
            flash('Cable number must be an integer.', 'danger')
            return redirect(url_for('links'))

    try:
        execute("UPDATE link SET cable_nr=?, status=?, notes=?, trunk_vlans=? WHERE id=?",
                (cable_nr, status, notes, trunk_vlans, link_id))

        # Update or insert cable_ref type if we have a cable number
        if cable_nr is not None:
            existing = query("SELECT nr FROM cable_ref WHERE nr=?", (cable_nr,), one=True)
            if existing:
                execute("UPDATE cable_ref SET type=? WHERE nr=?", (cable_type, cable_nr))
            else:
                execute("INSERT INTO cable_ref (nr, type) VALUES (?, ?)", (cable_nr, cable_type))

        flash('Link updated.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('links'))

@app.route('/link/<int:link_id>/delete', methods=['POST'])
def link_delete(link_id):
    try:
        execute("DELETE FROM link WHERE id=?", (link_id,))
        flash('Link deleted.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('links'))


@app.route('/api/device/<int:dev_id>/ifaces')
def api_device_ifaces(dev_id):
    from flask import jsonify
    ifaces = query("SELECT id, name, kind FROM iface WHERE device_id=? ORDER BY CAST(name AS INTEGER), name", (dev_id,))
    return jsonify([dict(r) for r in ifaces])


@app.route('/validate')
def validate():
    issues = []

    dup_ip = query("""
        SELECT i.ip, GROUP_CONCAT(d.hostname, ', ') as hosts
        FROM iface i JOIN device d ON d.id=i.device_id
        WHERE i.ip IS NOT NULL GROUP BY i.ip HAVING COUNT(*)>1
    """)
    for r in dup_ip:
        issues.append(('warning', 'Duplicate IP', f"{r['ip']} → {r['hosts']}"))

    dup_mac = query("""
        SELECT i.mac, GROUP_CONCAT(d.hostname, ', ') as hosts
        FROM iface i JOIN device d ON d.id=i.device_id
        WHERE i.mac IS NOT NULL GROUP BY i.mac HAVING COUNT(*)>1
    """)
    for r in dup_mac:
        issues.append(('warning', 'Duplicate MAC', f"{r['mac']} → {r['hosts']}"))

    orphans = query("""
        SELECT hostname FROM device
        WHERE id NOT IN (SELECT DISTINCT device_id FROM iface)
    """)
    for r in orphans:
        issues.append(('info', 'Orphan device (no interfaces)', r['hostname']))

    return render_template('validate.html', issues=issues)


@app.route('/vlans')
def vlans():
    vlan_list = query("SELECT * FROM vlan ORDER BY vid")
    members = {}
    for v in vlan_list:
        members[v['vid']] = query("""
            SELECT d.hostname, d.kind, d.id as dev_id, i.name as iface_name, i.ip
            FROM iface i JOIN device d ON d.id=i.device_id
            WHERE i.vlan_id=? ORDER BY d.hostname
        """, (v['id'],))
    return render_template('vlans.html', vlans=vlan_list, members=members)


@app.route('/vlans/add', methods=['POST'])
def vlan_add():
    vid  = request.form.get('vid', '').strip()
    name = request.form.get('name', '').strip() or None
    subnet  = request.form.get('subnet', '').strip() or None
    routing = 1 if request.form.get('routing_enabled') else 0
    if not vid or not vid.isdigit():
        flash('VID must be a number.', 'danger')
        return redirect(url_for('vlans'))
    try:
        execute("INSERT INTO vlan (vid, name, subnet, routing_enabled) VALUES (?,?,?,?)",
                (int(vid), name, subnet, routing))
        flash(f'VLAN {vid} added.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('vlans'))


@app.route('/vlans/<int:vlan_id>/edit', methods=['POST'])
def vlan_edit(vlan_id):
    name   = request.form.get('name', '').strip() or None
    subnet = request.form.get('subnet', '').strip() or None
    routing = 1 if request.form.get('routing_enabled') else 0
    try:
        execute("UPDATE vlan SET name=?, subnet=?, routing_enabled=? WHERE id=?",
                (name, subnet, routing, vlan_id))
        flash('VLAN updated.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('vlans'))


@app.route('/vlans/<int:vlan_id>/delete', methods=['POST'])
def vlan_delete(vlan_id):
    row = query("SELECT vid, name FROM vlan WHERE id=?", (vlan_id,), one=True)
    if not row:
        flash('Not found.', 'danger')
        return redirect(url_for('vlans'))
    count = query("SELECT COUNT(*) as n FROM iface WHERE vlan_id=?", (vlan_id,), one=True)['n']
    if count:
        flash(f'Cannot delete VLAN {row["vid"]}: {count} interface(s) still assigned.', 'danger')
        return redirect(url_for('vlans'))
    execute("DELETE FROM vlan WHERE id=?", (vlan_id,))
    flash(f'VLAN {row["vid"]} deleted.', 'success')
    return redirect(url_for('vlans'))


@app.route('/links')
def links():
    switch     = request.args.get('switch', '').strip()
    cable_type = request.args.get('cable_type', '').strip()

    sql = """
        SELECT l.id, l.cable_nr, l.status, cr.type as cable_type,
               da.hostname as a_host, da.id as a_dev_id, ia.name as a_port,
               db.hostname as b_host, db.id as b_dev_id, ib.name as b_port
        FROM link l
        LEFT JOIN cable_ref cr ON cr.nr = l.cable_nr
        JOIN iface ia ON ia.id = l.a_iface_id
        JOIN device da ON da.id = ia.device_id
        JOIN iface ib ON ib.id = l.b_iface_id
        JOIN device db ON db.id = ib.device_id
        WHERE 1=1
    """
    args = []
    if switch:
        sql += " AND (da.hostname = ? OR db.hostname = ?)"
        args += [switch, switch]
    if cable_type:
        sql += " AND cr.type = ?"
        args.append(cable_type)
    sql += " ORDER BY l.cable_nr NULLS LAST, da.hostname"

    all_links   = query(sql, args)
    switches    = query("SELECT hostname FROM device WHERE kind='switch' ORDER BY hostname")
    cable_types = query("SELECT DISTINCT type FROM cable_ref WHERE type IS NOT NULL ORDER BY type")

    return render_template('links.html', links=all_links,
        switches=switches, cable_types=cable_types,
        sel_switch=switch, sel_cable_type=cable_type)



@app.route('/settings')
def settings():
    kinds    = query("SELECT id, value FROM enum_value WHERE category='device_kind'    ORDER BY value")
    statuses = query("SELECT id, value FROM enum_value WHERE category='device_status'  ORDER BY value")
    services = query("SELECT id, name, category FROM service ORDER BY category, name")
    svc_usage = {r['service_id']: r['n'] for r in query(
        "SELECT service_id, COUNT(*) as n FROM device_service GROUP BY service_id")}
    return render_template('settings.html', kinds=kinds, statuses=statuses,
                           services=services, svc_usage=svc_usage)

@app.route('/device/<int:dev_id>/service/add', methods=['POST'])
def device_service_add(dev_id):
    service_id = request.form.get('service_id', '').strip()
    role       = request.form.get('role', '').strip() or None
    notes      = request.form.get('notes', '').strip() or None
    if not service_id:
        flash('Please select a service.', 'danger')
        return redirect(url_for('device', dev_id=dev_id))
    try:
        execute(
            "INSERT OR IGNORE INTO device_service (device_id, service_id, role, notes) VALUES (?,?,?,?)",
            (dev_id, int(service_id), role, notes))
        flash('Service added.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('device', dev_id=dev_id))


@app.route('/device_service/<int:ds_id>/edit', methods=['POST'])
def device_service_edit(ds_id):
    role   = request.form.get('role', '').strip() or None
    notes  = request.form.get('notes', '').strip() or None
    dev_id = request.form.get('dev_id', '')
    try:
        execute("UPDATE device_service SET role=?, notes=? WHERE id=?", (role, notes, ds_id))
        flash('Updated.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('device', dev_id=int(dev_id)))


@app.route('/device_service/<int:ds_id>/delete', methods=['POST'])
def device_service_delete(ds_id):
    dev_id = request.form.get('dev_id', '')
    try:
        execute("DELETE FROM device_service WHERE id=?", (ds_id,))
        flash('Service removed.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('device', dev_id=int(dev_id)))


@app.route('/settings/service/add', methods=['POST'])
def service_add():
    name     = request.form.get('name', '').strip()
    category = request.form.get('category', '').strip()
    if not name or category not in ('epics', 'os'):
        flash('Name and valid category (epics/os) required.', 'danger')
        return redirect(url_for('settings'))
    try:
        execute("INSERT INTO service (name, category) VALUES (?, ?)", (name, category))
        flash(f'Service "{name}" added.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('settings'))


@app.route('/settings/service/<int:svc_id>/delete', methods=['POST'])
def service_delete(svc_id):
    row = query("SELECT name FROM service WHERE id=?", (svc_id,), one=True)
    if not row:
        flash('Not found.', 'danger')
        return redirect(url_for('settings'))
    in_use = query("SELECT COUNT(*) as n FROM device_service WHERE service_id=?",
                   (svc_id,), one=True)['n']
    if in_use > 0:
        name = row['name']
        flash(f'Cannot delete "{name}" — used by {in_use} device(s). '
              'Remove the assignments first.', 'danger')
        return redirect(url_for('settings'))
    name = row['name']
    execute("DELETE FROM service WHERE id=?", (svc_id,))
    flash(f'Service "{name}" removed.', 'success')
    return redirect(url_for('settings'))


@app.route('/settings/enum/add', methods=['POST'])
def enum_add():
    category = request.form['category']
    value    = request.form['value'].strip().lower().replace(' ', '_')
    if category not in ('device_kind', 'device_status'):
        flash('Invalid category.', 'danger')
        return redirect(url_for('settings'))
    if not value:
        flash('Value cannot be empty.', 'danger')
        return redirect(url_for('settings'))
    try:
        execute("INSERT INTO enum_value (category, value) VALUES (?, ?)", (category, value))
        flash(f'Added "{value}".', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('settings'))

@app.route('/settings/enum/<int:enum_id>/delete', methods=['POST'])
def enum_delete(enum_id):
    row = query("SELECT category, value FROM enum_value WHERE id=?", (enum_id,), one=True)
    if not row:
        flash('Not found.', 'danger')
        return redirect(url_for('settings'))
    # Warn if value is still in use
    col = 'kind' if row['category'] == 'device_kind' else 'status'
    count = query(f"SELECT COUNT(*) as n FROM device WHERE {col}=?", (row['value'],), one=True)['n']
    if count > 0:
        flash(f'Cannot delete "{row["value"]}" — still used by {count} device(s).', 'danger')
        return redirect(url_for('settings'))
    execute("DELETE FROM enum_value WHERE id=?", (enum_id,))
    flash(f'Removed "{row["value"]}".', 'success')
    return redirect(url_for('settings'))

# ── IP list ───────────────────────────────────────────────────────────────────
@app.route('/iplist')
def iplist():
    import ipaddress
    rows = query("""
        SELECT i.ip, i.prefix, i.name as iface_name, i.mac, i.kind as iface_kind,
               d.id as dev_id, d.hostname, d.kind as dev_kind, d.vendor_model,
               d.os, d.status, d.purpose,
               l.name as location_name, l.rack
        FROM iface i
        JOIN device d ON d.id = i.device_id
        LEFT JOIN location l ON l.id = d.location_id
        WHERE i.ip IS NOT NULL AND i.ip != ''
        ORDER BY i.ip
    """)

    def ip_sort_key(row):
        try:
            return ipaddress.ip_address(row['ip'])
        except ValueError:
            return ipaddress.ip_address('255.255.255.255')

    sorted_rows = sorted(rows, key=ip_sort_key)
    return render_template('iplist.html', rows=sorted_rows)


# ── Debug route (login audit log) ────────────────────────────────────────────
@app.route('/debug/login')
def debug_login():
    """Shows last 50 login attempts. Readable by anyone but contains no secrets."""
    from flask import jsonify
    return jsonify(list(_login_log))





# ── Services ──────────────────────────────────────────────────────────────────

@app.route('/services')
def services():
    # All services with their devices, grouped
    rows = query("""
        SELECT s.id as svc_id, s.name as svc_name,
               d.id as dev_id, d.hostname, d.kind, d.status,
               ds.role
        FROM service s
        LEFT JOIN device_service ds ON ds.service_id = s.id
        LEFT JOIN device d ON d.id = ds.device_id
        ORDER BY s.name, d.hostname
    """)
    # Group by service
    from collections import OrderedDict
    services_map = OrderedDict()
    for r in rows:
        svc = r['svc_name']
        if svc not in services_map:
            services_map[svc] = {'id': r['svc_id'], 'devices': []}
        if r['dev_id'] is not None:
            services_map[svc]['devices'].append(r)
    return render_template('services.html', services=services_map)

# ── Cable overview ────────────────────────────────────────────────────────────

@app.route('/cables')
def cables_overview():
    rows = query("""
        SELECT cr.*,
               COUNT(l.id) as link_count
        FROM cable_ref cr
        LEFT JOIN link l ON l.cable_nr = cr.nr
        GROUP BY cr.nr
        ORDER BY cr.nr
    """)
    return render_template('cables.html', rows=rows)


# ── Cable compare (Level 2) ───────────────────────────────────────────────────

# Field mapping: (live_key, snap_col, display_label)
_CABLE_FIELDS = [
    ('Type',          'type',   'Type / cable spec'),
    ('Connector-1',   'con1',   'Connector 1'),
    ('Equipment-1',   'equip1', 'Equipment 1'),
    ('Location-1',    'loc1',   'Location 1'),
    ('Connector-2',   'con2',   'Connector 2'),
    ('Equipment-2',   'equip2', 'Equipment 2'),
    ('Location-2',    'loc2',   'Location 2'),
    ('Note',          'note',   'Note'),
]


def _fetch_cable_ref_live(nr):
    """Fetch cable data from the live cable DB and return a dict of raw fields.
    Returns None on failure. Uses only stdlib — no requests/bs4 needed."""
    import urllib.request, ssl, re
    select_nr = str(nr)[1:] if str(nr).startswith('7') else str(nr)
    url = f"https://oldpc-02.freia.internal.uu.se/php/cables/go.php?proj=7&select={select_nr}"
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode   = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(url, context=ctx, timeout=10) as resp:
            html = resp.read().decode('utf-8', errors='replace')
    except Exception as e:
        return None, str(e)
    # Parse rows: <tr><td>Label:</td>\n...<input ... value="..." ...>
    fields = {}
    for m in re.finditer(
            r'<td>([^<]+?):</td>\s*<td><input[^>]*value="([^"]*)"',
            html, re.DOTALL):
        fields[m.group(1).strip()] = m.group(2).strip()
    # Last changed line
    m2 = re.search(r'Last changed by:\s*([^\n<]+)', html)
    fields['_last_changed'] = m2.group(1).strip() if m2 else ''
    return fields, None


def _parse_length(type_str):
    """Try to extract a numeric metre value from a type string like 'CAT6 (grey) 35 m'."""
    import re
    m = re.search(r'(\d+(?:\.\d+)?)\s*m\b', type_str or '', re.IGNORECASE)
    return float(m.group(1)) if m else None


@app.route('/cable/<int:nr>')
def cable_compare(nr):
    links_data = query("""
        SELECT l.id, l.status, l.notes, l.cable_nr, l.trunk_vlans,
               ai.name as a_port, ad.hostname as a_host, ad.id as a_dev_id,
               bi.name as b_port, bd.hostname as b_host, bd.id as b_dev_id
        FROM link l
        JOIN iface ai ON ai.id = l.a_iface_id
        JOIN device ad ON ad.id = ai.device_id
        JOIN iface bi ON bi.id = l.b_iface_id
        JOIN device bd ON bd.id = bi.device_id
        WHERE l.cable_nr = ?
    """, (nr,))
    ref = query("SELECT * FROM cable_ref WHERE nr = ?", (nr,), one=True)
    return render_template('cable_compare.html',
                           nr=nr, links=links_data, ref=ref)



@app.route('/cable/<int:nr>/refresh', methods=['POST'])
def cable_refresh(nr):
    """Re-fetch cable data from the live cable DB and update the cable_ref snapshot."""
    fields, err = _fetch_cable_ref_live(nr)
    if err or not fields:
        flash(f'Could not reach cable DB: {err or "empty response"}', 'danger')
        return redirect(url_for('cable_compare', nr=nr))
    type_str  = fields.get('Type', '')
    length_m  = _parse_length(type_str)
    from datetime import datetime
    now = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    existing = query("SELECT id FROM cable_ref WHERE nr = ?", (nr,), one=True)
    if existing:
        execute("""UPDATE cable_ref
                   SET type=?, length_m=?, loc1=?, equip1=?, con1=?,
                       loc2=?, equip2=?, con2=?, note=?, extracted_at=?
                   WHERE nr=?""",
                (type_str,
                 length_m,
                 fields.get('Location-1',''),
                 fields.get('Equipment-1',''),
                 fields.get('Connector-1',''),
                 fields.get('Location-2',''),
                 fields.get('Equipment-2',''),
                 fields.get('Connector-2',''),
                 fields.get('Note',''),
                 now,
                 nr))
    else:
        execute("""INSERT INTO cable_ref
                       (nr, type, length_m, loc1, equip1, con1,
                        loc2, equip2, con2, note, extracted_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (nr, type_str, length_m,
                 fields.get('Location-1',''),
                 fields.get('Equipment-1',''),
                 fields.get('Connector-1',''),
                 fields.get('Location-2',''),
                 fields.get('Equipment-2',''),
                 fields.get('Connector-2',''),
                 fields.get('Note',''),
                 now))
    last = fields.get('_last_changed', '')
    flash(f'Snapshot updated. Cable DB last changed by: {last}' if last
          else 'Snapshot updated with new data.', 'success')
    return redirect(url_for('cable_compare', nr=nr))


@app.route('/cable/<int:nr>/preview')
def cable_preview(nr):
    """Fetch live data from cable DB and show side-by-side comparison with snapshot."""
    ref = query("SELECT * FROM cable_ref WHERE nr = ?", (nr,), one=True)
    fields, err = _fetch_cable_ref_live(nr)
    if err or not fields:
        flash(f'Could not reach cable DB: {err or "empty response"}', 'danger')
        return redirect(url_for('cable_compare', nr=nr))

    comparison = []
    has_diff = False
    for live_key, snap_col, label in _CABLE_FIELDS:
        snap_val = ((ref[snap_col] or '').strip() if ref else '')
        live_val = fields.get(live_key, '').strip()
        diff = snap_val != live_val
        if diff:
            has_diff = True
        comparison.append({
            'label':    label,
            'snapshot': snap_val or '—',
            'live':     live_val or '—',
            'diff':     diff,
        })

    return render_template('cable_preview.html',
                           nr=nr,
                           comparison=comparison,
                           has_diff=has_diff,
                           last_changed=fields.get('_last_changed', ''))

# ── Run ───────────────────────────────────────────────────────────────────────
if __name__ == '__main__':
    print(f'DB: {LABNET_PATH}')
    host = os.environ.get('FLASK_HOST', '0.0.0.0')
    port = int(os.environ.get('FLASK_PORT', 5000))
    debug = os.environ.get('FLASK_DEBUG', '0') == '1'
    app.run(debug=debug, host=host, port=port)
