"""Persistencia y ejecución periódica de alertas, cobertura y modelos analíticos."""
import hashlib
import hmac
import json
import secrets
import threading
from datetime import date, timedelta

from analytics import now, parse_time
from actions import parse_zone
from store import connect, all_reports
from intelligence import analyze_zones, reactive_signals, quality_report, coverage_summary, fingerprint
from forecasting import train_and_validate, forecast, metadata_hash

ALERT_STATES = {'new': 'Nueva', 'acknowledged': 'En revisión', 'resolved': 'Resuelta', 'dismissed': 'Descartada', 'expired': 'Vencida'}
ROLES = {'admin', 'analyst', 'reviewer'}

def update_attention(db, data, actor):
    from schema_v4 import event
    rid,status=data.get('id'),data.get('status');note=data.get('note','');area=data.get('assigned_area','')
    if not isinstance(rid,str) or status not in {'pending','attending','closed'}:
        raise ValueError('Reporte o estado de atención no válido.')
    if not isinstance(note,str) or not 6<=len(note.strip())<=600 or not isinstance(area,str) or len(area)>120:
        raise ValueError('Documenta la atención con una nota y un responsable de hasta 120 caracteres.')
    stamp=now().isoformat()
    with connect(db) as con:
        old=con.execute('SELECT * FROM reports WHERE id=?',(rid,)).fetchone()
        if old is None or old['status'] in {'descartado','duplicado'}:raise ValueError('No se puede atender este reporte.')
        if status!='pending' and not area.strip():raise ValueError('Asigna un responsable antes de iniciar o cerrar la atención.')
        due=old['due_at']
        if data.get('due_at'):
            try:due=parse_time(data['due_at']).isoformat()
            except (ValueError,TypeError):raise ValueError('Plazo acordado no válido.')
            if parse_time(due)<parse_time(old['created_at']):raise ValueError('El plazo no puede ser anterior a la recepción.')
        con.execute('UPDATE reports SET attention_status=?,assigned_area=?,attended_at=?,resolved_at=?,due_at=? WHERE id=?',
            (status,area.strip(),old['attended_at'] or (stamp if status!='pending' else None),stamp if status=='closed' else None,due,rid))
        event(con,'report',rid,actor,'attention',dict(old),{'status':status,'assigned_area':area.strip(),'note':note.strip()},stamp)
    audit(db,actor,'attention_updated',rid,{'status':status})

def decision_history(db, kind=None, target=None):
    with connect(db) as con:
        records=[dict(r) for r in con.execute('SELECT * FROM decision_events WHERE (? IS NULL OR kind=?) AND (? IS NULL OR target=?) ORDER BY id DESC LIMIT 200',(kind,kind,target,target))]
    for r in records:
        r['before']=json.loads(r.pop('before_json'));r['after']=json.loads(r.pop('after_json'))
    return records


def audit(db, actor, event, target, details=None):
    with connect(db) as con:
        con.execute('INSERT INTO audit_log(actor,event,target,details_json,created_at) VALUES (?,?,?,?,?)',
                    (actor, event, str(target), json.dumps(details or {}, ensure_ascii=False), now().isoformat()))


def load(db):
    rows = all_reports(db)
    with connect(db) as con:
        history = [dict(r) for r in con.execute('SELECT * FROM history ORDER BY timestamp,id')]
        coverage = [dict(r) for r in con.execute('SELECT * FROM coverage ORDER BY start_date')]
    return rows, history, coverage


def add_coverage(db, data, actor):
    zone = data.get('zone', 'all')
    if zone != 'all' and (not isinstance(zone, str) or parse_zone(zone) is None):
        raise ValueError('Zona de cobertura no válida.')
    try:
        start, end = date.fromisoformat(data['start_date']), date.fromisoformat(data['end_date'])
    except (ValueError, TypeError, KeyError):
        raise ValueError('Indica un intervalo de cobertura válido.')
    source, note = data.get('source'), data.get('note', '')
    if source not in {'demo', 'field'} or start > end or end > now().date() or (end-start).days > 730:
        raise ValueError('La cobertura debe ser pasada, de hasta 731 días, y declarar su procedencia.')
    if not isinstance(note, str) or not 12 <= len(note.strip()) <= 600:
        raise ValueError('Explica cómo se verificó la cobertura en 12 a 600 caracteres.')
    with connect(db) as con:
        cur = con.execute('INSERT INTO coverage(zone,start_date,end_date,source,note,actor,created_at) VALUES (?,?,?,?,?,?,?)',
                          (zone, start.isoformat(), end.isoformat(), source, note.strip(), actor, now().isoformat()))
        rid = cur.lastrowid
    audit(db, actor, 'coverage_created', rid, {'zone': zone, 'source': source, 'start': start.isoformat(), 'end': end.isoformat()})
    return rid


def sync_alerts(db, signals, clock=None):
    from schema_v4 import event
    stamp = (clock or now()).isoformat()
    with connect(db) as con:
        prior = {}
        for row in con.execute('SELECT * FROM alerts ORDER BY id'):
            prior[row['base_key'] or row['signal_key']] = dict(row)
        con.execute('UPDATE alerts SET signal_present=0')
        seen = set()
        for signal in signals:
            base=signal['key'];seen.add(base);old=prior.get(base)
            new_episode=old is None or (old['status'] in {'resolved','dismissed','expired'} and not old['signal_present'])
            evidence=json.dumps(signal['evidence'],ensure_ascii=False)
            if new_episode:
                episode=old['episode']+1 if old else 1
                key=base if episode==1 else base+':episode:'+str(episode)
                cur=con.execute('INSERT INTO alerts(signal_key,base_key,episode,zone,kind,severity,title,evidence_json,recommendation,first_seen,last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                    (key,base,episode,signal['zone'],signal['kind'],signal['severity'],signal['title'],evidence,signal['recommendation'],stamp,stamp))
                event(con,'alert',cur.lastrowid,'monitor','new_episode',{},signal,stamp)
            else:
                con.execute('UPDATE alerts SET severity=?,evidence_json=?,recommendation=?,last_seen=?,signal_present=1 WHERE id=?',
                    (signal['severity'],evidence,signal['recommendation'],stamp,old['id']))
                if not old['signal_present']:
                    event(con,'alert',old['id'],'monitor','signal_returned',old,signal,stamp)
        for base,old in prior.items():
            if base not in seen and old['signal_present']:
                # Una se?al inactiva no cierra una atenci?n humana ni un reporte grave.
                status='expired' if old['status']=='new' and old['kind']!='reactive' else old['status']
                con.execute('UPDATE alerts SET status=? WHERE id=?',(status,old['id']))
                event(con,'alert',old['id'],'monitor','signal_inactive',old,{'status':status,'signal_present':0},stamp)


def list_alerts(db, zone='all', limit=200):
    with connect(db) as con:
        records = [dict(r) for r in con.execute("SELECT * FROM alerts WHERE (?='all' OR zone=?) ORDER BY CASE WHEN status IN ('new','acknowledged') THEN 0 ELSE 1 END,CASE WHEN severity='alta' THEN 0 ELSE 1 END,last_seen DESC,id DESC LIMIT ?", (zone, zone, limit))]
    for r in records:
        r['evidence'] = json.loads(r.pop('evidence_json'))
        r['status_label'] = ALERT_STATES[r['status']]
    return records


def update_alert(db, data, actor):
    aid, status = data.get('id'), data.get('status')
    assignee, note = data.get('assignee', ''), data.get('note', '')
    if type(aid) is not int or status not in {'new', 'acknowledged', 'resolved', 'dismissed'}:
        raise ValueError('Alerta o estado no válido.')
    if not isinstance(assignee, str) or len(assignee) > 120 or not isinstance(note, str) or not 6 <= len(note.strip()) <= 600:
        raise ValueError('Incluye una nota de 6 a 600 caracteres y un responsable de hasta 120.')
    with connect(db) as con:
        previous = con.execute('SELECT * FROM alerts WHERE id=?', (aid,)).fetchone()
        if previous is None:
            raise ValueError('Alerta no encontrada.')
        con.execute('UPDATE alerts SET status=?,assignee=?,note=? WHERE id=?', (status, assignee.strip(), note.strip(), aid))
        from schema_v4 import event
        event(con,'alert',aid,actor,'review',dict(previous),{'status':status,'assignee':assignee.strip(),'note':note.strip()},now().isoformat())
    audit(db, actor, 'alert_updated', aid, {'from': previous['status'], 'to': status})


def model_runs(db, scope=None):
    with connect(db) as con:
        records = [dict(r) for r in con.execute('SELECT * FROM model_runs ORDER BY id DESC LIMIT 100')]
    result = []
    for row in records:
        value = json.loads(row['result_json'])
        value.update(id=row['id'], status=row['status'], actor=row['actor'])
        if scope is None or value['scope'] == scope:
            result.append(value)
    return result


def approve_model(db, mid, actor):
    candidate = next((m for m in model_runs(db) if m['id'] == mid), None)
    if candidate is None:
        raise ValueError('Modelo no encontrado.')
    if candidate['synthetic'] or not candidate['eligible']:
        raise ValueError('No se puede aprobar: faltan datos reales, cobertura o criterios de validación. Consulta las puertas de aprobación.')
    rows, history, coverage = load(db)
    if (now()-parse_time(candidate['trained_at']) > timedelta(days=7) or candidate['data_hash'] != fingerprint(rows)
            or candidate.get('history_hash') != metadata_hash(history) or candidate.get('coverage_hash') != metadata_hash(coverage)):
        raise ValueError('El conjunto cambió o la evaluación venció. Entrena y evalúa de nuevo antes de aprobar.')
    with connect(db) as con:
        con.execute("UPDATE model_runs SET status='approved' WHERE id=?", (mid,))
    audit(db, actor, 'model_approved', mid, {'data_hash': candidate['data_hash']})


def prediction_snapshot(db, model, rows, history, clock=None):
    clock = clock or now()
    key = f"{model['id']}:{clock.replace(minute=0,second=0,microsecond=0).isoformat()}:{fingerprint(rows)}:{metadata_hash(history)}"
    with connect(db) as con:
        existing = con.execute('SELECT id,result_json FROM prediction_runs WHERE run_key=?', (key,)).fetchone()
    if existing:
        return {**json.loads(existing['result_json']), 'prediction_id': existing['id'], 'experimental': model['status'] != 'approved'}
    result = forecast(model, rows, history, clock)
    with connect(db) as con:
        con.execute('INSERT OR IGNORE INTO prediction_runs(run_key,model_id,result_json,created_at) VALUES (?,?,?,?)',
                    (key, model['id'], json.dumps(result), clock.isoformat()))
        rid = con.execute('SELECT id FROM prediction_runs WHERE run_key=?', (key,)).fetchone()[0]
    return {**result, 'prediction_id': rid}


def select_forecast(db, rows, history, scope, zone='all', clock=None):
    candidates = model_runs(db, scope)
    if not candidates:
        return {'available': False, 'reason': 'Aún no se ha entrenado y evaluado un modelo para estos filtros.'}
    model = next((m for m in candidates if m['status'] == 'approved'), candidates[0])
    if model['status'] == 'approved' and (clock or now())-parse_time(model['trained_at']) > timedelta(days=7):
        return {'available': False, 'reason': 'La evaluación operativa venció; actualiza el entrenamiento y la validación.'}
    if not model['synthetic'] and model['status'] != 'approved':
        return {'available': False, 'reason': 'Modelo candidato pendiente de validación y aprobación.', 'model_id': model['id']}
    result = prediction_snapshot(db, model, rows, history, clock)
    if zone != 'all' and zone not in result['zones']:
        return {'available': False, 'reason': 'La zona no estaba representada en el entrenamiento.'}
    if zone == 'all':
        # Los límites se conservan por zona; no sumar intervalos marginales como si fueran conjuntos.
        dates = next(iter(result['zones'].values()))
        series = [{'date': p['date'], 'expected': round(sum(points[i]['expected'] for points in result['zones'].values()), 3),
                   'baseline': round(sum(points[i]['baseline'] for points in result['zones'].values()), 3),
                   'lower': None, 'upper': None} for i, p in enumerate(dates)]
    else:
        series = result['zones'][zone]
    return {**{k: v for k, v in result.items() if k not in {'zones','windows'}}, 'available': True, 'series': series,
            'model_id': model['id'], 'evaluation': model['evaluation'],
            'window_forecast':result.get('windows',{}).get(zone,{'available':False,'reason':'Selecciona una celda y entrena el modelo para evaluar ventanas horarias.'}),
            'reason': 'Experimento con datos sintéticos; no habilitado para decisiones operativas.' if model['synthetic'] else 'Modelo aprobado para el alcance evaluado.',
            'interval_note': 'Los intervalos se muestran al seleccionar una zona. El agregado muestra solo la suma de valores esperados.' if zone == 'all' else 'Intervalo aproximado del 80 % para conteos; no es una probabilidad de delito.'}


class TrainingJobs:
    def __init__(self, db):
        self.db, self.lock, self.jobs = db, threading.Lock(), {}

    def start(self, scope, actor):
        with self.lock:
            if any(j['status'] == 'running' for j in self.jobs.values()):
                raise ValueError('Ya hay un entrenamiento en curso. Espera a que termine.')
            jid = secrets.token_hex(12)
            self.jobs[jid] = {'id': jid, 'status': 'running', 'started_at': now().isoformat()}
            if len(self.jobs) > 20:
                self.jobs.pop(next(k for k in self.jobs if k != jid))
        def run():
            try:
                rows, history, coverage = load(self.db)
                def progress(message):
                    with self.lock:self.jobs[jid]['progress']=message
                result = train_and_validate(rows, history, coverage, scope=scope,progress=progress)
                with connect(self.db) as con:
                    cur = con.execute('INSERT INTO model_runs(scope_json,status,result_json,actor,created_at) VALUES (?,?,?,?,?)',
                                      (json.dumps(scope, sort_keys=True), result['status'], json.dumps(result), actor, now().isoformat()))
                    mid = cur.lastrowid
                audit(self.db, actor, 'model_trained', mid, {'scope': scope, 'synthetic': result['synthetic']})
                result['id'] = mid
                prediction_snapshot(self.db, result, rows, history)
                with self.lock:
                    self.jobs[jid].update(status='completed', model_id=mid, finished_at=now().isoformat())
            except Exception as error:
                with self.lock:
                    self.jobs[jid].update(status='failed', error=str(error), finished_at=now().isoformat())
        threading.Thread(target=run, daemon=True, name='majes-training').start()
        return dict(self.jobs[jid])

    def get(self, jid):
        with self.lock:
            if jid not in self.jobs:
                raise ValueError('Entrenamiento no encontrado.')
            return dict(self.jobs[jid])


class Monitor:
    def __init__(self, db, interval=300):
        self.db, self.interval = db, interval
        self.stop_event, self.wake_event, self.lock = threading.Event(), threading.Event(), threading.Lock()
        self.last_run, self.error, self.thread = None, None, None

    def refresh(self):
        with self.lock:
            rows, history, coverage = load(self.db)
            result = analyze_zones(rows, coverage=coverage)
            from intelligence import daily_changes
            daily=daily_changes(rows,history,coverage)
            signals=[{'key':'daily-anomaly:'+d['zone'],'zone':d['zone'],'kind':'anomaly','severity':'alta',
                'title':'Aumento de reportes revisados en 24 horas','evidence':d,
                'recommendation':'Verificar duplicados y cambios de captación antes de decidir la respuesta.'}
                for d in daily if d['anomaly']]
            sync_alerts(self.db, result['signals']+reactive_signals(rows)+signals)
            for model in model_runs(self.db)[:3]:
                if model['synthetic'] or model['status'] == 'approved':
                    prediction_snapshot(self.db, model, rows, history)
            self.last_run, self.error = now().isoformat(), None

    def start(self):
        def run():
            while not self.stop_event.is_set():
                try:
                    self.refresh()
                except Exception as error:
                    self.error = str(error)
                self.wake_event.wait(self.interval)
                self.wake_event.clear()
        self.thread = threading.Thread(target=run, daemon=True, name='majes-monitor')
        self.thread.start()

    def wake(self):
        self.wake_event.set()

    def stop(self):
        self.stop_event.set(); self.wake_event.set()
        if self.thread:
            self.thread.join(timeout=5)


def create_user(db, username, password, role, actor):
    if not isinstance(username, str) or not 3 <= len(username) <= 40 or not username.replace('_', '').replace('-', '').isalnum():
        raise ValueError('Usuario: 3 a 40 letras, números, guion o guion bajo.')
    if not isinstance(password, str) or not 12 <= len(password) <= 200 or role not in ROLES:
        raise ValueError('Usa una contraseña de 12 a 200 caracteres y un rol válido.')
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600000).hex()
    with connect(db) as con:
        if con.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone():
            raise ValueError('El usuario ya existe.')
        con.execute('INSERT INTO users(username,password_hash,salt,role,created_at) VALUES (?,?,?,?,?)',
                    (username, digest, salt, role, now().isoformat()))
    audit(db, actor, 'user_created', username, {'role': role})


def authenticate(db, username, password):
    with connect(db) as con:
        user = con.execute('SELECT * FROM users WHERE username=? AND active=1', (username,)).fetchone()
    if user is None:
        # Igualar el trabajo de hash cuando el usuario no existe.
        hashlib.pbkdf2_hmac('sha256', password.encode(), b'0'*16, 600000)
        return None
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(user['salt']), 600000).hex()
    return {'username': username, 'role': user['role']} if hmac.compare_digest(digest, user['password_hash']) else None
