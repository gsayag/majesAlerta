#!/usr/bin/env python3
"""Servidor local del prototipo Majes Alerta. Python 3.10+, sin pip."""
import argparse
import base64
import csv
import hmac
import io
import json
import math
import mimetypes
import os
import re
import secrets
import time
import tempfile
from datetime import timedelta
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from analytics import (BOUNDS, CENTER, TYPES, STATUSES, VALUE_BANDS, UIT_YEAR, now, parse_time, statistics, priority,
                       duplicate_candidates, harm, critical_reasons, value_label, spatial_index, spatial_candidates)
from insights import enhanced_statistics, management_metrics, cell_info, cell_key
from legal import LEGAL_CLASSES, FAMILIES, FORCES, CIRCUMSTANCES, classify, family as legal_family
from evaluation import evaluate
from ai_analysis import ai_available, analyze
from territory import territorial_statistics, validate_zone
from store import (init_db, all_reports, create_report, update_status, track, connect,
                   create_action, all_actions, update_action)
import actions as action_rules
import operations
import decision_engine
from intelligence import analyze_zones, quality_report, coverage_summary, fingerprint, scoped_rows, public_analysis
from maintenance import backup_database

ROOT = Path(__file__).resolve().parent
WEB = ROOT / 'web'
MAX_BODY = 1600000


class APIError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def validate_report(data):
    if data.get('consent') is not True:
        raise ValueError('Confirma que usas datos ficticios en esta demostración.')
    subtype = data.get('subtype')
    if subtype not in TYPES:
        raise ValueError('Selecciona una modalidad de robo válida.')
    description = data.get('description', '')
    if not isinstance(description, str) or not 12 <= len(description.strip()) <= 1200:
        raise ValueError('La descripción debe contener entre 12 y 1200 caracteres.')
    try:
        lat, lng = float(data['lat']), float(data['lng'])
    except (TypeError, KeyError, ValueError):
        raise ValueError('Selecciona una ubicación en el mapa.')
    if not math.isfinite(lat) or not math.isfinite(lng) or not (BOUNDS['south'] <= lat <= BOUNDS['north'] and BOUNDS['west'] <= lng <= BOUNDS['east']):
        raise ValueError('La ubicación debe estar dentro del área ilustrativa de El Pedregal, Majes.')
    try:
        event = parse_time(data['occurred_at'])
    except (ValueError, TypeError, KeyError, OverflowError):
        raise ValueError('Indica una fecha y hora válidas.')
    age = (now() - event).total_seconds()
    if age < -120 or age > 366 * 86400:
        raise ValueError('Usa una fecha pasada de los últimos 366 días.')
    if type(data.get('weapon')) is not bool or type(data.get('injury')) is not bool:
        raise ValueError('Los indicadores de arma y lesión deben ser sí o no.')
    value = data.get('value_band', 'sin_dato')
    if value not in VALUE_BANDS:
        raise ValueError('Selecciona un rango válido para el valor de lo sustraído.')
    force = data.get('force', 'sin_dato')
    if force not in FORCES:
        raise ValueError('Indica si hubo violencia o amenaza.')
    facts = data.get('circumstances', [])
    # 'organizacion' solo lo determina la revisión, no quien reporta.
    if not isinstance(facts, list) or any(f not in CIRCUMSTANCES or f == 'organizacion' for f in facts):
        raise ValueError('Circunstancias no válidas.')
    evidence = None
    request_id = data.get('client_request_id')
    if request_id is not None and (not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', request_id)):
        raise ValueError('El identificador de envío debe contener entre 32 y 128 caracteres seguros.')
    accuracy = data.get('location_accuracy')
    if accuracy is not None and (type(accuracy) not in (int, float) or not math.isfinite(accuracy) or not 0 <= accuracy <= 100000):
        raise ValueError('La precisión GPS debe ser una distancia válida en metros.')
    source = data.get('location_source')
    if source is not None and source not in {'gps', 'manual', 'demo'}:
        raise ValueError('Fuente de ubicación no válida.')
    basis_year = data.get('value_basis_year', UIT_YEAR)
    if type(basis_year) is not int or basis_year not in {2025, UIT_YEAR}:
        raise ValueError('Año de referencia del valor no válido.')
    if data.get('photo'):
        try:
            evidence = base64.b64decode(data['photo'], validate=True)
        except (ValueError, TypeError):
            raise ValueError('La imagen no es válida.')
        if len(evidence) > 1000000 or not evidence.startswith(b'\xff\xd8\xff') or not evidence.endswith(b'\xff\xd9'):
            raise ValueError('Solo se admite una imagen JPEG de hasta 1 MB.')
    return dict(subtype=subtype, description=description.strip(), occurred_at=event.isoformat(),
                lat=lat, lng=lng, weapon=data['weapon'], injury=data['injury'], value_band=value,
                force=force, circumstances=sorted(set(facts)), evidence=evidence,
                client_request_id=request_id, location_accuracy=accuracy, location_source=source,
                value_basis_year=basis_year)


class AppServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, db, password, datasets=None):
        self.db, self.password, self.sessions, self.attempts = db, password, {}, {}
        self.session_users = {}
        self.monitor = operations.Monitor(db)
        self.training = operations.TrainingJobs(db)
        self.db_paths={'current':db}
        expanded=ROOT/'data'/'scenarios-v4.sqlite3'
        if Path(db).resolve()==(ROOT/'data'/'demo.sqlite3').resolve() and expanded.exists():
            init_db(expanded,seed=False)
            self.db_paths['expanded']=str(expanded)
        for name,path in (datasets or {}).items():
            if name!='expanded' or not Path(path).is_file():raise ValueError('Conjunto ampliado no válido.')
            init_db(path,seed=False);self.db_paths[name]=str(path)
        self.monitors={k:self.monitor if k=='current' else operations.Monitor(v) for k,v in self.db_paths.items()}
        self.trainings={k:self.training if k=='current' else operations.TrainingJobs(v) for k,v in self.db_paths.items()}
        self.public_attempts = {}
        self.maps_key = os.environ.get('GOOGLE_MAPS_API_KEY', '')
        maps_file = ROOT / 'maps.local.json'
        if maps_file.exists():
            try:
                self.maps_key = self.maps_key or str(json.loads(maps_file.read_text(encoding='utf-8-sig')).get('google_maps_api_key',''))
            except (ValueError, OSError):
                print('No se pudo leer maps.local.json. Se usará OpenStreetMap.')
        super().__init__(address, Handler)

    def server_close(self):
        for monitor in self.monitors.values():monitor.stop()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    server_version = 'MajesDemo/4.0'

    @property
    def dataset(self):
        key=getattr(self,'_request_dataset',parse_qs(urlparse(self.path).query).get('dataset',['current'])[0])
        if key not in self.server.db_paths:raise APIError(400,'Conjunto de datos no disponible.')
        return key

    @property
    def db(self):return self.server.db_paths[self.dataset]

    @property
    def monitor(self):return self.server.monitors[self.dataset]

    @property
    def training(self):return self.server.trainings[self.dataset]

    def decision_bundle(self, rows, history, coverage, analysis, scope, zone):
        forecast=operations.select_forecast(self.db,rows,history,scope,zone)
        zones={}
        if forecast.get('prediction_id'):
            with connect(self.db) as con:
                row=con.execute('SELECT result_json FROM prediction_runs WHERE id=?',(forecast['prediction_id'],)).fetchone()
                if row:zones=json.loads(row[0])['zones']
        decisions=decision_engine.build(rows,analysis,scope,forecast,zones,zone)
        from intelligence import daily_changes
        decisions['recent_changes']=[r for r in daily_changes(rows,history,coverage) if zone=='all' or r['zone']==zone]
        return forecast,decisions

    def log_message(self, fmt, *args):
        # No registrar cuerpos ni códigos privados de seguimiento.
        print('%s %s' % (self.command, self.path.split('?')[0]))

    def respond(self, status, body, kind='application/json; charset=utf-8', headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        elif isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'strict-origin-when-cross-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' https://maps.googleapis.com https://maps.gstatic.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob: https://tile.openstreetmap.org https://*.googleapis.com https://*.gstatic.com https://*.google.com; connect-src 'self' https://*.googleapis.com https://*.gstatic.com https://*.google.com; worker-src 'self' blob:; frame-src https://*.google.com; frame-ancestors 'self'; base-uri 'self'; form-action 'self'")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def body(self):
        if self.headers.get('Sec-Fetch-Site') == 'cross-site':
            raise APIError(403, 'Solicitud de otro sitio no permitida.')
        if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            raise APIError(415, 'Se requiere application/json.')
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= MAX_BODY:
                raise APIError(413, 'El contenido excede el tamaño permitido.')
            value = json.loads(self.rfile.read(length))
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (ValueError, UnicodeDecodeError):
            raise APIError(400, 'JSON no válido.')

    def session(self):
        jar = cookies.SimpleCookie()
        try:
            jar.load(self.headers.get('Cookie', ''))
            token = jar['majes_session'].value
        except (KeyError, cookies.CookieError):
            return None
        if self.server.sessions.get(token, 0) > time.time():
            return token
        return None

    def require_admin(self, *roles):
        if not self.session():
            raise APIError(401, 'Ingresa al acceso de demostración para revisar reportes.')
        if roles and self.actor()['role'] not in roles:
            raise APIError(403, 'Tu rol no permite realizar esta operación.')

    def actor(self):
        return self.server.session_users.get(self.session(), {'username': 'sin_sesion', 'role': 'none'})

    def rate_limit(self, category, limit, seconds=60):
        key = (self.client_address[0], category)
        stamp = time.time()
        recent = [t for t in self.server.public_attempts.get(key, []) if t > stamp-seconds]
        if len(recent) >= limit:
            raise APIError(429, 'Demasiadas solicitudes. Espera antes de volver a intentar.')
        self.server.public_attempts[key] = recent+[stamp]

    def filters(self, query):
        try:
            days = int(query.get('days', ['30'])[0])
        except ValueError:
            raise APIError(400, 'Periodo no válido.')
        subtype = query.get('subtype', ['all'])[0]
        band = query.get('band', ['all'])[0]
        if days not in {7, 30, 60, 90, 180, 365, 540, 730} or subtype not in {'all', *TYPES} or band not in {'all', '0', '1', '2', '3'}:
            raise APIError(400, 'Filtro no válido.')
        return days, subtype, band

    def family_filter(self, query):
        value = query.get('family', ['all'])[0]
        if value not in {'all', *FAMILIES}:
            raise APIError(400, 'Filtro no válido.')
        return value

    def reports(self, query):
        """Reportes de la base, filtrados por familia (hurtos/robos) si se pidió."""
        rows = all_reports(self.db)
        fam = self.family_filter(query)
        return rows if fam == 'all' else [r for r in rows if legal_family(r) == fam]

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            url = urlparse(self.path)
            path, query = url.path, parse_qs(url.query)
            self._request_dataset=query.get('dataset',['current'])[0]
            if path == '/api/config':
                return self.respond(200, {'bounds': BOUNDS, 'center': CENTER, 'types': TYPES, 'statuses': STATUSES, 'value_bands': VALUE_BANDS,
                                          'legal_classes': LEGAL_CLASSES, 'families': FAMILIES, 'forces': FORCES,
                                          'circumstances': CIRCUMSTANCES, 'value_basis_year': UIT_YEAR,
                                          'ai_available': ai_available(), 'now': now().isoformat(), 'demo': True, 'google_maps_api_key': self.server.maps_key, 'map_provider': 'google' if self.server.maps_key else 'local', 'version': '4.0', 'datasets': list(self.server.db_paths), 'default_dataset': 'expanded' if 'expanded' in self.server.db_paths else 'current'})
            if path == '/api/session':
                # Pública: la web la usa para decidir qué menú mostrar. Nunca responde 401.
                if self.session():
                    return self.respond(200, {'authenticated': True, **self.actor()})
                return self.respond(200, {'authenticated': False})
            if path == '/api/health':
                return self.respond(200, {'ok': True, 'mode': 'local-demo'})
            if path in {'/api/stats', '/api/export.csv'}:
                result = territorial_statistics(self.reports(query), *self.filters(query),
                                                zone=validate_zone(query.get('zone', ['all'])[0]), family=self.family_filter(query))
                rows, history, coverage = operations.load(self.db)
                scope = dict(subtype=result['subtype'], band=result['band'], family=result['family'])
                intelligence = analyze_zones(rows, result['days'], **scope, zone=result['zone'], coverage=coverage)
                # La vista pública solo recibe celdas con umbral publicable.
                allowed = {c['name'] for c in result['zone_options']}
                result['intelligence'] = public_analysis(intelligence, allowed)
                result['coverage'] = coverage_summary(coverage, now().date()-timedelta(days=result['days']), now().date()-timedelta(days=1), result['zone'])
                result['forecast'] = operations.select_forecast(self.db, rows, history, scope, result['zone'])
                if path.endswith('.csv'):
                    stream = io.StringIO(newline='')
                    writer = csv.writer(stream)
                    writer.writerow(['celda_ilustrativa', 'latitud_centro', 'longitud_centro', 'reportes_validados_ficticios', 'indice_dano', 'periodo_dias',
                                     'desde', 'hasta', 'familia', 'modalidad', 'franja', 'zona_seleccionada', 'generado'])
                    for cell in result['cells']:
                        writer.writerow([cell['name'], round(cell['lat'], 4), round(cell['lng'], 4), cell['count'], cell['harm'], result['days'],
                                         result['period']['start'], result['period']['end'], result['family'], result['subtype'],
                                         result['band'], result['zone'], result['generated_at']])
                    return self.respond(200, '\ufeff' + stream.getvalue(), 'text/csv; charset=utf-8', {'Content-Disposition': 'attachment; filename="majes_datos_agregados_demo.csv"'})
                return self.respond(200, result)
            if path == '/api/evaluate':
                self.rate_limit('laboratory', 30)
                try:
                    params = [int(query.get(k, [v])[0]) for k,v in [('size','300'),('eps','250'),('min_samples','4'),('seed','42')]]
                    result = evaluate(*params)
                except (ValueError, TypeError):
                    raise APIError(400, 'Usa 100, 300, 600 o 1000 puntos; radio de 50 a 1000 m y mínimo de 3 a 30.')
                return self.respond(200, result)
            if path.startswith('/api/admin/'):
                self.require_admin()
                if path == '/api/admin/intelligence':
                    rows, history, coverage = operations.load(self.db)
                    days, subtype, band = self.filters(query)
                    fam, zone = self.family_filter(query), validate_zone(query.get('zone', ['all'])[0])
                    if self.monitor.last_run is None:
                        self.monitor.refresh()
                    scope = dict(subtype=subtype, band=band, family=fam)
                    analysis = analyze_zones(rows, days, **scope, zone=zone, coverage=coverage)
                    filtered = scoped_rows(rows, **scope, zone=zone)
                    forecast,decisions=self.decision_bundle(rows,history,coverage,analysis,scope,zone)
                    result = {'analysis': analysis, 'alerts': operations.list_alerts(self.db, zone),
                              'actions': all_actions(self.db),
                              'quality': quality_report(filtered), 'coverage': coverage,
                              'forecast': forecast,'decisions':decisions,'dataset':self.dataset,
                              'decision_history':operations.decision_history(self.db)[:40],
                              'models': operations.model_runs(self.db, scope),
                              'monitor': {'last_run': self.monitor.last_run, 'interval_seconds': self.monitor.interval,
                                          'error': self.monitor.error}, 'actor': self.actor(),
                              'data_hash': fingerprint(rows), 'generated_at': now().isoformat()}
                    return self.respond(200, result)
                if path == '/api/admin/decision-history':
                    return self.respond(200,{'events':operations.decision_history(self.db,query.get('kind',[None])[0],query.get('target',[None])[0])})
                if path == '/api/admin/dataset':
                    with connect(self.db) as con:
                        manifests=[json.loads(r[0]) for r in con.execute('SELECT manifest_json FROM dataset_manifests')]
                        counts=dict(con.execute('SELECT attention_status,count(*) FROM reports GROUP BY attention_status'))
                    return self.respond(200,{'dataset':self.dataset,'manifests':manifests,'attention_counts':counts})
                if path == '/api/admin/training-job':
                    return self.respond(200, self.training.get(query.get('id', [''])[0]))
                if path == '/api/admin/audit':
                    with connect(self.db) as con:
                        records = [dict(r) for r in con.execute('SELECT * FROM audit_log ORDER BY id DESC LIMIT 100')]
                    return self.respond(200, {'events': records})
                if path == '/api/admin/users':
                    self.require_admin('admin')
                    with connect(self.db) as con:
                        users = [dict(r) for r in con.execute('SELECT username,role,active,created_at FROM users ORDER BY username')]
                    return self.respond(200, {'users': users})
                if path == '/api/admin/backup':
                    self.require_admin('admin')
                    self.rate_limit('backup', 3)
                    with tempfile.TemporaryDirectory(prefix='majes-backup-') as folder:
                        target = Path(folder)/'respaldo.sqlite3'
                        backup_database(self.db, target)
                        body = target.read_bytes()
                    operations.audit(self.db, self.actor()['username'], 'backup_downloaded', 'database')
                    return self.respond(200, body, 'application/vnd.sqlite3', {'Content-Disposition': 'attachment; filename="Majes_respaldo_privado.sqlite3"'})
                if path == '/api/admin/metrics':
                    with connect(self.db) as con:
                        histories = [dict(h) for h in con.execute('SELECT report_id,status,timestamp FROM history')]
                        evidence = {r[0] for r in con.execute('SELECT report_id FROM evidence')}
                    result = management_metrics(self.reports(query), histories, evidence, *self.filters(query))
                    return self.respond(200, result)
                if path == '/api/admin/actions':
                    today = now().date()
                    rows = all_reports(self.db)
                    zones = sorted({cell_info(cell_key(r))['name'] for r in rows if r['status'] in {'validado', 'cerrado'}},
                                   key=lambda z: (z[6], int(z[7:])))
                    return self.respond(200, {'actions': action_rules.with_evaluation(all_actions(self.db), rows, today),
                                              'zones': zones, 'statuses': action_rules.ACTION_STATUSES,
                                              'sources': action_rules.SOURCES, 'today': today.isoformat()})
                if path == '/api/admin/session':
                    return self.respond(200, {'authenticated': True, **self.actor()})
                if path == '/api/admin/reports':
                    rows = all_reports(self.db)
                    limit = int(query.get('limit', ['200'])[0])
                    offset = int(query.get('offset', ['0'])[0])
                    status = query.get('status', ['all'])[0]
                    search = query.get('search', [''])[0]
                    if not 1 <= limit <= 500 or offset < 0 or status not in {'all', *STATUSES} or len(search)>80:
                        raise ValueError('Parámetros de paginación no válidos.')
                    counts = {key: sum(r['status']==key for r in rows) for key in STATUSES}
                    candidates = [r for r in rows if (status=='all' or r['status']==status) and search.lower() in r['id'].lower()]
                    index = spatial_index(rows)
                    with connect(self.db) as con:
                        photo_ids = {row[0] for row in con.execute('SELECT report_id FROM evidence')}
                    reports = [{**{k: v for k, v in r.items() if k != 'tracking'},
                                'priority': priority(r, spatial_candidates(index,r)),
                                'harm': harm(r), 'critical': critical_reasons(r), 'legal': classify(r),
                                'value_label': value_label(r),
                                'has_evidence': r['id'] in photo_ids} for r in candidates]
                    reports.sort(key=lambda r: r['created_at'], reverse=True)
                    reports.sort(key=lambda r: -r['priority']['score'])
                    page = reports[offset:offset+limit]
                    for r in page:
                        r['candidates'] = duplicate_candidates(r, spatial_candidates(index,r))
                    return self.respond(200, {'reports': page, 'total': len(reports), 'all_total': len(rows), 'counts': counts,
                                              'has_more': offset+limit<len(reports), 'offset': offset, 'limit': limit, 'actor': self.actor()})
                if path.startswith('/api/admin/evidence/'):
                    rid = unquote(path.rsplit('/', 1)[-1])
                    with connect(self.db) as con:
                        photo = con.execute('SELECT content FROM evidence WHERE report_id=?', (rid,)).fetchone()
                    if photo:
                        return self.respond(200, photo[0], 'image/jpeg')
                    raise APIError(404, 'No hay imagen para este reporte.')
            if path.startswith('/api/'):
                raise APIError(404, 'Ruta no encontrada.')
            routes = {'/', '/reportar', '/panel', '/gestion', '/seguimiento', '/gestion-datos', '/analisis', '/acciones', '/laboratorio', '/metodologia'}
            file = WEB / ('index.html' if path in routes else unquote(path).lstrip('/'))
            file = file.resolve()
            if WEB not in file.parents or not file.is_file():
                raise APIError(404, 'Archivo no encontrado.')
            kind = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'}.get(file.suffix) or mimetypes.guess_type(str(file))[0] or 'application/octet-stream'
            return self.respond(200, file.read_bytes(), kind)
        except APIError as e:
            self.respond(e.status, {'error': e.message})
        except (ValueError, TypeError, OverflowError) as e:
            self.respond(400, {'error': str(e) or 'Solicitud no válida.'})

    def do_POST(self):
        try:
            path = urlparse(self.path).path
            data = self.body()
            self._request_dataset = data.get("dataset", "current")
            if path == '/api/reports':
                self.rate_limit('capture', 30)
                report = create_report(self.db, validate_report(data))
                self.monitor.wake()
                return self.respond(201, {'id': report['id'], 'tracking': report['tracking'], 'status': report['status']})
            if path == '/api/track':
                self.rate_limit('tracking', 60)
                code = data.get('code', '')
                if not isinstance(code, str) or len(code) != 24:
                    raise APIError(404, 'Código no encontrado. Revisa los 24 caracteres.')
                found = track(self.db, code.strip().upper())
                if not found:
                    raise APIError(404, 'Código no encontrado.')
                return self.respond(200, found)
            if path == '/api/login':
                ip = self.client_address[0]
                recent = [t for t in self.server.attempts.get(ip, []) if t > time.time() - 60]
                self.server.attempts[ip] = recent
                if len(recent) >= 10:
                    raise APIError(429, 'Demasiados intentos. Espera un minuto.')
                password = data.get('password', '')
                username = data.get('username', '')
                actor = None
                if isinstance(username, str) and isinstance(password, str) and len(password) <= 200:
                    if username:
                        actor = operations.authenticate(self.server.db, username, password)
                    elif hmac.compare_digest(password.encode(), self.server.password.encode()):
                        actor = {'username': 'demo', 'role': 'admin'}
                if actor is None:
                    recent.append(time.time())
                    raise APIError(401, 'Contraseña de demostración incorrecta.')
                token = secrets.token_urlsafe(32)
                self.server.sessions[token] = time.time() + 8 * 3600
                self.server.session_users[token] = actor
                secure = '; Secure' if self.headers.get('X-Forwarded-Proto') == 'https' else ''
                return self.respond(200, {'ok': True}, headers={'Set-Cookie': 'majes_session=' + token + '; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800' + secure})
            if path == '/api/logout':
                token = self.session()
                if token:
                    self.server.sessions.pop(token, None)
                    self.server.session_users.pop(token, None)
                return self.respond(200, {'ok': True}, headers={'Set-Cookie': 'majes_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'})
            if path == '/api/admin/ai-analysis':
                self.require_admin('admin', 'analyst')
                query = {k: [str(data[k])] for k in ('days', 'subtype', 'band', 'family', 'zone') if k in data}
                days, subtype, band = self.filters(query)
                fam = self.family_filter(query)
                registered = action_rules.with_evaluation(all_actions(self.db), all_reports(self.db), now().date())
                all_rows, histories, coverage = operations.load(self.db)
                selected_zone = validate_zone(query.get('zone', ['all'])[0])
                scope = dict(subtype=subtype, band=band, family=fam)
                signals = analyze_zones(all_rows, days, **scope, zone=selected_zone, coverage=coverage)
                forecast,decisions = self.decision_bundle(all_rows,histories,coverage,signals,scope,selected_zone)
                analytical = {'decisiones':decisions['preventive'],'preventivo': [{'zona': p['name'], 'tendencia': p['trend'], 'semanas_recurrentes': p['recurrent_weeks'],
                                              'anomalia': p['anomaly'], 'cobertura': p['coverage']['status']} for p in signals['profiles'][:12]],
                              'reactivo': {'alertas_activas': sum(a['status'] in {'new','acknowledged'} for a in operations.list_alerts(self.db, selected_zone)),
                                           'alcance': 'Alertas persistentes de la zona; todas las modalidades.'},
                              'predictivo': forecast, 'confiabilidad': 'Resultados condicionados por muestra, cobertura y procedencia. Nunca son certezas.'}
                result = analyze(self.reports(query), days, subtype, band, fam, refresh=data.get('refresh') is True,
                                 actions=registered, zone=selected_zone, analytical=analytical)
                with connect(self.db) as con:
                    run = con.execute('INSERT INTO analysis_runs(scope_json,data_hash,result_json,actor,created_at) VALUES (?,?,?,?,?)',
                                      (json.dumps(query), fingerprint(all_reports(self.db)), json.dumps(result), self.actor()['username'], now().isoformat()))
                    result['analysis_id'] = run.lastrowid
                return self.respond(200, result)
            if path == '/api/admin/monitor/refresh':
                self.require_admin('admin', 'analyst')
                self.monitor.refresh()
                return self.respond(200, {'last_run': self.monitor.last_run})
            if path == '/api/admin/alerts/update':
                self.require_admin('admin', 'analyst', 'reviewer')
                operations.update_alert(self.db, data, self.actor()['username'])
                return self.respond(200, {'ok': True})
            if path == '/api/admin/coverage':
                self.require_admin('admin')
                rid = operations.add_coverage(self.db, data, self.actor()['username'])
                self.monitor.wake()
                return self.respond(201, {'id': rid})
            if path == '/api/admin/models/train':
                self.require_admin('admin', 'analyst')
                query = {k: [str(data[k])] for k in ('days', 'subtype', 'band', 'family') if k in data}
                _, subtype, band = self.filters(query)
                return self.respond(202, self.training.start(dict(subtype=subtype, band=band, family=self.family_filter(query)), self.actor()['username']))
            if path == '/api/admin/models/approve':
                self.require_admin('admin')
                if type(data.get('id')) is not int:
                    raise ValueError('Identificador de modelo no válido.')
                operations.approve_model(self.db, data['id'], self.actor()['username'])
                return self.respond(200, {'ok': True})
            if path == '/api/admin/users':
                self.require_admin('admin')
                operations.create_user(self.db, data.get('username'), data.get('password'), data.get('role'), self.actor()['username'])
                return self.respond(201, {'ok': True})
            if path == '/api/admin/actions':
                self.require_admin('admin', 'analyst')
                created = create_action(self.db, action_rules.validate(data, now().date()), actor=self.actor()['username'])
                return self.respond(201, {'id': created['id']})
            if path == '/api/admin/proposals':
                self.require_admin('admin','analyst')
                query={k:[str(data[k])] for k in ('days','subtype','family','band') if k in data}
                days,subtype,band=self.filters(query);zone=validate_zone(data.get('zone'))
                scope=dict(subtype=subtype,band=band,family=self.family_filter(query))
                rows,history,coverage=operations.load(self.db)
                analysis=analyze_zones(rows,days,**scope,zone=zone,coverage=coverage)
                forecast,bundle=self.decision_bundle(rows,history,coverage,analysis,scope,zone)
                proposal=next((p for p in bundle['preventive'] if p['key']==data.get('key')),None)
                if proposal is None:raise ValueError('La propuesta cambió. Actualiza la celda antes de registrarla.')
                clean=action_rules.validate({'zone':zone,'title':proposal['action'],'responsible':data.get('responsible') or proposal['suggested_area'],
                    'start_date':data.get('start_date'),'subtype':proposal['subtype'] or 'all','family':scope['family'],'source':'reglas'},now().date())
                w=proposal['windows'][0] if proposal['windows'] else None
                clean.update(priority=proposal['priority'],problem=proposal['problem'],proposal_key=proposal['key'],
                    evidence_json=json.dumps(proposal,ensure_ascii=False),policy_version=proposal['policy_version'],
                    source_prediction_id=proposal['prediction']['id'] if proposal['prediction'] else None,
                    weekdays_json=json.dumps([w['weekday']]) if w else '[]',start_minute=w['start_minute'] if w else None,
                    end_minute=w['end_minute'] if w else None,target_outcome=proposal['target_outcome'],
                    windows_json=json.dumps(proposal['windows']),
                    schedule='; '.join(f"{x['day']} {x['start']}–{x['end']}" for x in proposal['windows']) if w else 'Horario pendiente de validación')
                created=create_action(self.db,clean,actor=self.actor()['username'])
                return self.respond(201,{'id':created['id'],'status':created['status']})
            if path == '/api/admin/attention':
                self.require_admin('admin','reviewer')
                operations.update_attention(self.db,data,self.actor()['username'])
                self.monitor.wake()
                return self.respond(200,{'ok':True})
            if path == '/api/admin/actions/update':
                self.require_admin('admin', 'analyst')
                aid, status, notes = data.get('id'), data.get('status'), data.get('notes', '')
                if type(aid) is not int or status not in action_rules.ACTION_STATUSES:
                    raise ValueError('Acción o estado no válido.')
                if status=='aprobada':self.require_admin('admin')
                if not isinstance(notes, str) or len(notes) > 600:
                    raise ValueError('La nota debe tener hasta 600 caracteres.')
                update_action(self.db, aid, status, notes.strip(), actor=self.actor()['username'])
                return self.respond(200, {'ok': True})
            if path == '/api/admin/status':
                self.require_admin('admin', 'reviewer')
                rid, status, note = data.get('id'), data.get('status'), data.get('note', '')
                legal_class = data.get('legal_class') or None
                if legal_class is not None and legal_class not in LEGAL_CLASSES:
                    raise ValueError('Figura legal no válida.')
                original = data.get('duplicate_of') if status == 'duplicado' else None
                if not isinstance(rid, str) or status not in STATUSES:
                    raise ValueError('Reporte o estado no válido.')
                if not isinstance(note, str) or not 6 <= len(note.strip()) <= 400:
                    raise ValueError('Escribe una nota de revisión de 6 a 400 caracteres.')
                if status == 'duplicado' and not isinstance(original, str):
                    raise ValueError('Indica el identificador del reporte original.')
                update_status(self.db, rid, status, note.strip(), original, legal_class, actor=self.actor()['username'])
                self.monitor.wake()
                return self.respond(200, {'ok': True})
            raise APIError(404, 'Ruta no encontrada.')
        except APIError as e:
            self.respond(e.status, {'error': e.message})
        except (ValueError, TypeError, OverflowError) as e:
            self.respond(400, {'error': str(e) or 'Solicitud no válida.'})


def main():
    parser = argparse.ArgumentParser(description='Majes Alerta - demo local')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=int(os.environ.get('PORT', '8000')))
    parser.add_argument('--db', default=str(ROOT / 'data' / 'demo.sqlite3'))
    parser.add_argument('--empty', action='store_true', help='Crear la base sin reportes sintéticos (solo en una base nueva).')
    parser.add_argument('--scenarios',help='Base sintética ampliada independiente.')
    parser.add_argument('--strictPort', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    init_db(args.db, seed=not args.empty)
    server = AppServer((args.host, args.port), args.db, os.environ.get('DEMO_ADMIN_PASSWORD', 'MajesDemo2026!'),{'expanded':args.scenarios} if args.scenarios else None)

    for monitor in server.monitors.values(): monitor.start()
    print(f'Majes Alerta listo en http://{args.host}:{args.port}', flush=True)
    print('Demo universitario con datos ficticios. Ctrl+C para salir.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nServidor detenido.')
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
