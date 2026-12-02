"""SQLite local y datos sintéticos reproducibles para la demostración."""
import json
import hashlib
import random
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from analytics import now, TYPES, UIT_YEAR

COLUMNS = ('id', 'tracking', 'subtype', 'occurred_at', 'created_at', 'lat', 'lng', 'description',
           'weapon', 'injury', 'status', 'synthetic', 'duplicate_of', 'value_band',
           'force', 'circumstances', 'legal_class')
# Columnas agregadas después de la primera versión: se crean al abrir bases antiguas.
MIGRATIONS = {'value_band': "TEXT NOT NULL DEFAULT 'sin_dato'", 'force': "TEXT NOT NULL DEFAULT 'sin_dato'",
              'circumstances': "TEXT NOT NULL DEFAULT '[]'", 'legal_class': 'TEXT',
              'client_request_id': 'TEXT', 'request_hash': 'TEXT',
              'location_accuracy': 'REAL', 'location_source': 'TEXT',
              'value_basis_year': 'INTEGER NOT NULL DEFAULT 2025'}
INSERT = f"INSERT INTO reports ({','.join(COLUMNS)}) VALUES ({','.join('?' * len(COLUMNS))})"

# Valor típico por modalidad para los datos sintéticos.
SEED_VALUES = {'persona': (['bajo', 'medio', 'alto'], [62, 30, 8]),
               'negocio': (['bajo', 'medio', 'alto', 'muy_alto'], [30, 40, 24, 6]),
               'vivienda': (['bajo', 'medio', 'alto', 'muy_alto'], [20, 40, 30, 10]),
               'vehiculo': (['alto', 'muy_alto'], [45, 55])}
SEED_FACTS = {'dos_o_mas': .30, 'casa_habitada': .50, 'destreza': .12, 'vehiculo_medio': .15, 'uso_momentaneo': .03}


@contextmanager
def connect(path):
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    try:
        with con:
            yield con
    finally:
        con.close()


def init_db(path, seed=True):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as con:
        con.executescript('''
          CREATE TABLE IF NOT EXISTS reports (
            id TEXT PRIMARY KEY, tracking TEXT UNIQUE NOT NULL, subtype TEXT NOT NULL,
            occurred_at TEXT NOT NULL, created_at TEXT NOT NULL, lat REAL NOT NULL,
            lng REAL NOT NULL, description TEXT NOT NULL, weapon INTEGER NOT NULL,
            injury INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'recibido',
            synthetic INTEGER NOT NULL DEFAULT 1, duplicate_of TEXT,
            FOREIGN KEY (duplicate_of) REFERENCES reports(id));
          CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, report_id TEXT NOT NULL,
            status TEXT NOT NULL, timestamp TEXT NOT NULL, note TEXT NOT NULL,
            FOREIGN KEY (report_id) REFERENCES reports(id));
          CREATE INDEX IF NOT EXISTS reports_time ON reports(occurred_at);
          CREATE TABLE IF NOT EXISTS actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, zone TEXT NOT NULL, title TEXT NOT NULL,
            responsible TEXT NOT NULL, schedule TEXT NOT NULL DEFAULT '', band TEXT NOT NULL DEFAULT 'all',
            start_date TEXT NOT NULL, end_date TEXT NOT NULL, status TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'manual', notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS evidence (
            report_id TEXT PRIMARY KEY, content BLOB NOT NULL,
            FOREIGN KEY (report_id) REFERENCES reports(id));
          CREATE TABLE IF NOT EXISTS coverage (
            id INTEGER PRIMARY KEY AUTOINCREMENT, zone TEXT NOT NULL, start_date TEXT NOT NULL,
            end_date TEXT NOT NULL, source TEXT NOT NULL, note TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, signal_key TEXT NOT NULL UNIQUE, zone TEXT NOT NULL,
            kind TEXT NOT NULL, severity TEXT NOT NULL, title TEXT NOT NULL, evidence_json TEXT NOT NULL,
            recommendation TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new', assignee TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '', first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
            signal_present INTEGER NOT NULL DEFAULT 1);
          CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL, event TEXT NOT NULL,
            target TEXT NOT NULL, details_json TEXT NOT NULL, created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS model_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, scope_json TEXT NOT NULL, status TEXT NOT NULL,
            result_json TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS prediction_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_key TEXT UNIQUE NOT NULL, model_id INTEGER NOT NULL,
            result_json TEXT NOT NULL, created_at TEXT NOT NULL, FOREIGN KEY(model_id) REFERENCES model_runs(id));
          CREATE TABLE IF NOT EXISTS analysis_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, scope_json TEXT NOT NULL, data_hash TEXT NOT NULL,
            result_json TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, salt TEXT NOT NULL,
            role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS alerts_zone_status ON alerts(zone,status);
        ''')
        existing = {c[1] for c in con.execute('PRAGMA table_info(reports)')}
        for column, definition in MIGRATIONS.items():
            if column not in existing:
                con.execute(f'ALTER TABLE reports ADD COLUMN {column} {definition}')
        con.execute('CREATE UNIQUE INDEX IF NOT EXISTS reports_client_request ON reports(client_request_id)')
        history_columns = {c[1] for c in con.execute('PRAGMA table_info(history)')}
        for column, definition in {'actor': "TEXT NOT NULL DEFAULT 'legacy'", 'legal_class': 'TEXT'}.items():
            if column not in history_columns:
                con.execute(f'ALTER TABLE history ADD COLUMN {column} {definition}')
        action_columns = {c[1] for c in con.execute('PRAGMA table_info(actions)')}
        for column, definition in {'subtype': "TEXT NOT NULL DEFAULT 'all'", 'family': "TEXT NOT NULL DEFAULT 'all'",
                                   'origin_alert_id': 'INTEGER', 'origin_analysis_id': 'INTEGER',
                                   'created_by': "TEXT NOT NULL DEFAULT 'legacy'"}.items():
            if column not in action_columns:
                con.execute(f'ALTER TABLE actions ADD COLUMN {column} {definition}')
        count = con.execute('SELECT count(*) FROM reports').fetchone()[0]
        from schema_v4 import migrate
        migrate(con)
        if count and not con.execute('SELECT 1 FROM coverage LIMIT 1').fetchone():
            legacy_seed = con.execute("SELECT count(*),min(occurred_at),max(occurred_at) FROM reports WHERE id LIKE 'MJ-DEMO-%' AND synthetic=1").fetchone()
            if legacy_seed[0] == 180:
                con.execute('INSERT INTO coverage(zone,start_date,end_date,source,note,actor,created_at) VALUES (?,?,?,?,?,?,?)',
                            ('all', legacy_seed[1][:10], legacy_seed[2][:10], 'demo',
                             'Intervalo de la semilla sintética anterior; no es cobertura de campo.', 'migration', now().isoformat()))
        if count or not seed:
            return
        rng = random.Random(20261024)
        clock = now()
        con.execute('INSERT INTO coverage(zone,start_date,end_date,source,note,actor,created_at) VALUES (?,?,?,?,?,?,?)',
                    ('all', (clock.date()-timedelta(days=83)).isoformat(), clock.date().isoformat(), 'demo',
                     'Cobertura del generador sintético, no de observación real.', 'seed', clock.isoformat()))
        centers = [(-16.3567, -72.1875), (-16.3490, -72.1800), (-16.3665, -72.1970), (-16.371, -72.174)]
        for i in range(180):
            lat, lng = rng.choices(centers, [45, 26, 20, 9])[0]
            lat += rng.gauss(0, .0010)
            lng += rng.gauss(0, .0011)
            day = rng.choices([rng.randrange(0, 30), rng.randrange(30, 84)], [68, 32])[0]
            hour = rng.choices([rng.randrange(0, 6), rng.randrange(6, 12), rng.randrange(12, 18), rng.randrange(18, 24)], [12, 14, 30, 44])[0]
            event = (clock - timedelta(days=day)).replace(hour=hour, minute=rng.randrange(60), second=0, microsecond=0)
            if event > clock:
                event = clock - timedelta(minutes=rng.randrange(10, 180))
            status = rng.choices(['validado', 'cerrado', 'recibido'], [60, 24, 16])[0]
            rid = f'MJ-DEMO-{i + 1:04d}'
            subtype = rng.choice(list(TYPES))
            weapon, injury = int(rng.random() < .28), int(rng.random() < .12)
            # Generador aparte para no alterar la secuencia original de los datos sintéticos.
            extra = random.Random(i)
            bands, weights = SEED_VALUES[subtype]
            value = extra.choices(bands, weights)[0]
            if injury:
                force = 'violencia'
            elif weapon:
                force = 'amenaza'
            else:
                force = extra.choices(['sin_violencia', 'amenaza', 'violencia'], [62, 23, 15])[0]
            facts = [k for k, p in SEED_FACTS.items() if extra.random() < p]
            if subtype != 'vivienda' and 'casa_habitada' in facts:
                facts.remove('casa_habitada')
            row = (rid, secrets.token_hex(12).upper(), subtype, event.isoformat(),
                   (event + timedelta(minutes=5)).isoformat(), lat, lng,
                   'Registro ficticio para evaluar visualización y análisis. No corresponde a un hecho real.',
                   weapon, injury, status, 1, None, value, force, json.dumps(facts), None)
            con.execute(INSERT, row)
            con.execute('UPDATE reports SET value_basis_year=? WHERE id=?', (UIT_YEAR, rid))
            con.execute('INSERT INTO history(report_id,status,timestamp,note) VALUES (?,?,?,?)',
                        (rid, 'recibido', event.isoformat(), 'Registro sintético de demostración.'))
            if status != 'recibido':
                con.execute('INSERT INTO history(report_id,status,timestamp,note) VALUES (?,?,?,?)',
                            (rid, status, (event + timedelta(minutes=10)).isoformat(), 'Revisión simulada.'))


def all_reports(path):
    with connect(path) as con:
        return [dict(row) for row in con.execute('SELECT * FROM reports ORDER BY occurred_at DESC')]


def create_report(path, data):
    rid = 'MJ-' + secrets.token_hex(4).upper()
    tracking = secrets.token_hex(12).upper()
    created = now().isoformat()
    request_id = data.get('client_request_id')
    content = {k: v for k, v in data.items() if k != 'client_request_id'}
    if content.get('evidence'):
        content['evidence'] = hashlib.sha256(content['evidence']).hexdigest()
    request_hash = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    with connect(path) as con:
        # Serializa la comprobación y la inserción, también con reintentos concurrentes.
        con.execute('BEGIN IMMEDIATE')
        if request_id:
            existing = con.execute('SELECT * FROM reports WHERE client_request_id=?', (request_id,)).fetchone()
            if existing:
                if existing['request_hash'] != request_hash:
                    raise ValueError('El identificador de envío ya pertenece a otro contenido.')
                return dict(existing)
        con.execute(INSERT, (rid, tracking, data['subtype'], data['occurred_at'], created, data['lat'], data['lng'],
                             data['description'], int(data['weapon']), int(data['injury']), 'recibido', 1, None,
                             data.get('value_band', 'sin_dato'), data.get('force', 'sin_dato'),
                             json.dumps(data.get('circumstances', [])), None))
        con.execute('UPDATE reports SET client_request_id=?,request_hash=?,location_accuracy=?,location_source=?,value_basis_year=? WHERE id=?',
                    (request_id, request_hash, data.get('location_accuracy'), data.get('location_source'),
                     data.get('value_basis_year', UIT_YEAR), rid))
        con.execute('INSERT INTO history(report_id,status,timestamp,note) VALUES (?,?,?,?)',
                    (rid, 'recibido', created, 'Reporte recibido. Pendiente de revisión humana.'))
        if data.get('evidence'):
            con.execute('INSERT INTO evidence VALUES (?,?)', (rid, data['evidence']))
        from insights import cell_info, cell_key
        from schema_v4 import GRID_VERSION
        con.execute("UPDATE reports SET cell_id=?,grid_version=?,attention_status='pending' WHERE id=?",
                    (cell_info(cell_key(data))['name'], GRID_VERSION, rid))
        return dict(con.execute('SELECT * FROM reports WHERE id=?', (rid,)).fetchone())


def update_status(path, rid, status, note, duplicate_of=None, legal_class=None, actor='demo'):
    with connect(path) as con:
        current = con.execute('SELECT * FROM reports WHERE id=?', (rid,)).fetchone()
        if not current:
            raise ValueError('Reporte no encontrado.')
        if duplicate_of:
            target = con.execute('SELECT * FROM reports WHERE id=?', (duplicate_of,)).fetchone()
            if not target or target['id'] == rid or target['status'] in {'descartado', 'duplicado'}:
                raise ValueError('Selecciona un reporte original válido.')
        con.execute('UPDATE reports SET status=?,duplicate_of=?,legal_class=COALESCE(?,legal_class) WHERE id=?',
                    (status, duplicate_of, legal_class, rid))
        con.execute('INSERT INTO history(report_id,status,timestamp,note,actor,legal_class) VALUES (?,?,?,?,?,?)',
                    (rid, status, now().isoformat(), note, actor, legal_class or current['legal_class']))
        con.execute('INSERT INTO audit_log(actor,event,target,details_json,created_at) VALUES (?,?,?,?,?)',
                    (actor, 'report_review', rid, json.dumps({'from': current['status'], 'to': status,
                     'legal_before': current['legal_class'], 'legal_after': legal_class or current['legal_class']}), now().isoformat()))


def track(path, code):
    with connect(path) as con:
        row = con.execute('SELECT id,status,created_at FROM reports WHERE tracking=?', (code,)).fetchone()
        if not row:
            return None
        events = [dict(e) for e in con.execute('SELECT status,timestamp FROM history WHERE report_id=? ORDER BY id', (row['id'],))]
        return {**dict(row), 'history': events}


def create_action(path, data, actor='demo'):
    stamp = now().isoformat()
    with connect(path) as con:
        con.execute('BEGIN IMMEDIATE')
        if data.get('proposal_key'):
            existing=con.execute('SELECT * FROM actions WHERE proposal_key=?',(data['proposal_key'],)).fetchone()
            if existing:return dict(existing)
        for field, table in (('origin_alert_id', 'alerts'), ('origin_analysis_id', 'analysis_runs')):
            origin = data.get(field)
            if origin is not None:
                reference = con.execute(f'SELECT * FROM {table} WHERE id=?', (origin,)).fetchone()
                if reference is None or (table == 'alerts' and reference['zone'] != data['zone']):
                    raise ValueError('La referencia de origen no existe o corresponde a otra zona.')
        cur = con.execute("INSERT INTO actions (zone,title,responsible,schedule,band,start_date,end_date,status,source,"
                          "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (data['zone'], data['title'], data['responsible'], data['schedule'], data['band'],
                           data['start_date'], data['end_date'], data['status'], data['source'], stamp, stamp))
        aid = cur.lastrowid
        if data.get('source_prediction_id'):
            prediction=con.execute('SELECT result_json FROM prediction_runs WHERE id=?',(data['source_prediction_id'],)).fetchone()
            if prediction is None or data['zone'] not in json.loads(prediction[0])['zones']:
                raise ValueError('La predicción no corresponde a esta zona.')
        for field,default in [('priority','indeterminada'),('problem',''),('evidence_json','{}'),('policy_version','manual'),
              ('source_prediction_id',None),('proposal_key',None),('weekdays_json','[]'),('start_minute',None),('end_minute',None),('target_outcome',''),('windows_json','[]')]:
            con.execute('UPDATE actions SET '+field+'=? WHERE id=?',(data.get(field,default),aid))
        con.execute('UPDATE actions SET subtype=?,family=?,origin_alert_id=?,origin_analysis_id=?,created_by=? WHERE id=?',
                    (data.get('subtype', 'all'), data.get('family', 'all'), data.get('origin_alert_id'), data.get('origin_analysis_id'), actor, aid))
        con.execute('INSERT INTO audit_log(actor,event,target,details_json,created_at) VALUES (?,?,?,?,?)',
                    (actor, 'action_created', str(aid), json.dumps({'zone': data['zone'], 'source': data['source']}), stamp))
        from schema_v4 import event
        event(con,'action',aid,actor,'proposed',{},data,stamp)
        return dict(con.execute('SELECT * FROM actions WHERE id=?', (aid,)).fetchone())


def all_actions(path):
    with connect(path) as con:
        return [dict(r) for r in con.execute('SELECT * FROM actions ORDER BY start_date DESC, id DESC')]


def update_action(path, action_id, status, notes, actor='demo'):
    with connect(path) as con:
        current=con.execute('SELECT * FROM actions WHERE id=?', (action_id,)).fetchone()
        if current is None:
            raise ValueError('Acción no encontrada.')
        from actions import TRANSITIONS
        if status!=current['status'] and status not in TRANSITIONS.get(current['status'],set()):
            raise ValueError('Transición no permitida. Evalúa, aprueba y programa antes de ejecutar.')
        if not notes.strip():raise ValueError('Documenta la decisión tomada.')
        con.execute('UPDATE actions SET status=?, notes=?, updated_at=? WHERE id=?',
                    (status, notes, now().isoformat(), action_id))
        if status=='en_ejecucion' and current['status']!=status:
            con.execute('UPDATE actions SET actual_started_at=? WHERE id=?',(now().isoformat(),action_id))
        if status=='ejecutada' and current['status']!=status:
            con.execute('UPDATE actions SET actual_finished_at=? WHERE id=?',(now().isoformat(),action_id))
        from schema_v4 import event
        event(con,'action',action_id,actor,'state_changed',dict(current),{'status':status,'notes':notes},now().isoformat())
        con.execute('INSERT INTO audit_log(actor,event,target,details_json,created_at) VALUES (?,?,?,?,?)',
                    (actor, 'action_updated', str(action_id), json.dumps({'status': status}), now().isoformat()))
