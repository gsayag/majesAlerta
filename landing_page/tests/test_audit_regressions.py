import csv
import io
import json
import http.client
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

import ai_analysis
import analytics
import actions
from analytics import LIMA, now, value_label
from insights import enhanced_statistics
from legal import suggest
from server import AppServer
from store import init_db, create_report, update_status, all_reports, connect
from territory import territorial_statistics, validate_zone
from test_demo import record

CLOCK = datetime(2026, 11, 29, 12, tzinfo=LIMA)
ZONE = 'Celda E4'


def rows():
    return [record(str(i), event=CLOCK-timedelta(days=1), created_at=CLOCK.isoformat(), value_band='medio', force='sin_violencia') for i in range(4)]


class AnalysisRegressionTests(unittest.TestCase):
    def setUp(self):
        ai_analysis._cache.clear()

    def analyze(self, reports=None, **kwargs):
        with patch.object(ai_analysis, 'anthropic', None):
            return ai_analysis.analyze(reports if reports is not None else rows(), clock=kwargs.pop('clock', CLOCK), **kwargs)

    def test_cache_changes_with_day_and_report_contents(self):
        first = self.analyze()
        self.assertTrue(self.analyze()['cached'])
        tomorrow = self.analyze(clock=CLOCK+timedelta(days=1))
        self.assertFalse(tomorrow['cached'])
        self.assertNotEqual(first['context']['periodo'], tomorrow['context']['periodo'])
        changed = rows()
        changed[0]['injury'] = True
        self.assertFalse(self.analyze(changed)['cached'])

    def test_action_content_and_evaluation_change_fingerprint(self):
        a = {'id': 1, 'status': 'en_curso', 'title': 'Primera acción', 'evaluation': {'after': 1}}
        b = {**a, 'title': 'Otra acción'}
        c = {**a, 'evaluation': {'after': 8}}
        self.assertNotEqual(ai_analysis._fingerprint(rows(), [a]), ai_analysis._fingerprint(rows(), [b]))
        self.assertNotEqual(ai_analysis._fingerprint(rows(), [a]), ai_analysis._fingerprint(rows(), [c]))

    def test_cache_does_not_share_mutable_results(self):
        first = self.analyze()
        first['analysis']['resumen'] = 'ALTERADO'
        second = self.analyze()
        self.assertNotEqual(second['analysis']['resumen'], 'ALTERADO')

    def test_actions_do_not_forward_free_text(self):
        action = dict(zone=ZONE, title='Patrullaje MARCADOR_PRIVADO', responsible='Juan MARCADOR_PRIVADO',
                      status='en_curso', start_date='2026-11-01', end_date='2026-11-30',
                      band_label='18:00–23:59', evaluation={'state': 'pronto', 'verdict': 'MARCADOR_PRIVADO'})
        context = ai_analysis.build_context(rows(), clock=CLOCK, actions=[action])
        self.assertNotIn('MARCADOR_PRIVADO', json.dumps(ai_analysis._public(context)))
        self.assertEqual(context['acciones_registradas'][0]['accion'], 'Patrullaje')

    def test_llm_cannot_replace_calculated_statistics(self):
        context = ai_analysis.build_context(rows(), clock=CLOCK)
        proposal = {'resumen': '999999 hechos confirmados', 'zonas_prioritarias': [
            {'zona': ZONE, 'prioridad': 'alta', 'diagnostico': '999999 hechos', 'indicador': '999999',
             'acciones': [{'accion': 'Revisar los registros', 'responsable': 'Municipalidad', 'cuando': 'Esta semana'}]}]}
        result = ai_analysis.grounded_analysis(proposal, context)
        self.assertNotIn('999999', json.dumps(result))
        self.assertEqual(result['zonas_prioritarias'][0]['acciones'][0]['accion'], 'Revisar los registros')
        self.assertIn('28 días', result['zonas_prioritarias'][0]['indicador'])

    def test_ai_selection_scopes_context_and_cache(self):
        reports = rows()+[record('other'+str(i), lat=-16.372, lng=-72.170, event=CLOCK) for i in range(3)]
        result = self.analyze(reports, zone=ZONE)
        self.assertEqual(result['context']['totales']['validados'], 4)
        self.assertTrue(all(z['zona'] == ZONE for z in result['context']['zonas']))
        self.assertFalse(self.analyze(reports)['cached'])

    def test_dbscan_is_computed_once_per_statistics_query(self):
        with patch('analytics.dbscan', wraps=analytics.dbscan) as algorithm:
            enhanced_statistics(rows(), clock=CLOCK)
        self.assertEqual(algorithm.call_count, 1)


class TerritoryRegressionTests(unittest.TestCase):
    def test_zone_scopes_all_series_and_preserves_navigation(self):
        reports = rows()+[record('other'+str(i), lat=-16.372, lng=-72.170, event=CLOCK) for i in range(3)]
        s = territorial_statistics(reports, clock=CLOCK, zone=ZONE)
        self.assertEqual(s['total'], 4)
        self.assertEqual(sum(d['count'] for d in s['timeline']), 4)
        self.assertEqual(sum(map(sum, s['matrix'])), 4)
        self.assertEqual(sum(d['count'] for d in s['modalities']), 4)
        self.assertEqual(len(s['zone_options']), 2)
        self.assertEqual(len(s['map_cells']), 2)
        self.assertFalse(s['forecast']['available'])
        self.assertIsNone(s['coverage']['observed_days'])

    def test_sparse_previous_zone_counts_are_reserved(self):
        s = territorial_statistics(rows()+[record('old', event=CLOCK-timedelta(days=8))], 7, clock=CLOCK, zone=ZONE)
        self.assertIsNone(s['previous_total'])
        self.assertIsNone(s['difference'])
        self.assertTrue(all(d['previous_count'] is None for d in s['timeline']))

    def test_sparse_current_zone_is_not_published(self):
        with self.assertRaises(ValueError):
            territorial_statistics(rows()[:2], clock=CLOCK, zone=ZONE)

    def test_zone_bounds_and_invalid_types(self):
        for zone in ('Celda A0', 'Celda Z99', 'Celda J9', 'Barrio X', None, 1):
            with self.assertRaises(ValueError, msg=zone):
                validate_zone(zone)

    def test_legacy_value_ranges_keep_their_meaning(self):
        r = {**rows()[0], 'value_basis_year': 2025, 'value_band': 'medio',
             'occurred_at': CLOCK.replace(hour=10).isoformat()}
        self.assertIn('536', value_label(r))
        self.assertEqual(suggest(r)['confidence'], 'baja')
        self.assertTrue(any('cruza el umbral' in reason for reason in suggest(r)['reasons']))


class ActionRegressionTests(unittest.TestCase):
    def evaluate(self, before, after, rest_before=0, rest_after=0):
        reports = []
        for label, n, days, outside in [('b', before, 20, False), ('a', after, 1, False),
                                        ('rb', rest_before, 20, True), ('ra', rest_after, 1, True)]:
            for i in range(n):
                reports.append(record(label+str(i), lat=-16.372 if outside else -16.357,
                                      lng=-72.170 if outside else -72.187,
                                      event=CLOCK-timedelta(days=days)))
        action = {'zone': ZONE, 'start_date': (CLOCK.date()-timedelta(days=13)).isoformat(),
                  'end_date': CLOCK.date().isoformat(), 'band': 'all'}
        return actions.evaluate(action, reports, CLOCK.date())

    def test_smaller_drop_than_rest_is_not_called_similar(self):
        result = self.evaluate(10, 9, 10, 5)
        self.assertEqual(result['state'], 'menor_descenso')
        self.assertEqual(result['relative_change_pp'], 40)

    def test_missing_comparator_is_explicit(self):
        self.assertEqual(self.evaluate(10, 5)['state'], 'sin_comparacion')


class CaptureRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name)/'test.sqlite3')
        init_db(self.db, seed=False)
        self.data = dict(subtype='persona', description='Caso ficticio para reintentos.', occurred_at=now().isoformat(),
                         lat=-16.357, lng=-72.187, weapon=False, injury=False, force='sin_violencia',
                         client_request_id='a'*48, evidence=b'\xff\xd8\xff\xd9', location_accuracy=14,
                         location_source='gps', value_basis_year=2026)

    def tearDown(self):
        self.tmp.cleanup()

    def test_concurrent_retries_share_id_tracking_history_and_evidence(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: create_report(self.db, self.data), range(2)))
        self.assertEqual(results[0]['id'], results[1]['id'])
        self.assertEqual(results[0]['tracking'], results[1]['tracking'])
        self.assertEqual(len(all_reports(self.db)), 1)
        with connect(self.db) as con:
            self.assertEqual(con.execute('SELECT count(*) FROM history').fetchone()[0], 1)
            self.assertEqual(con.execute('SELECT count(*) FROM evidence').fetchone()[0], 1)
        self.assertEqual(results[0]['location_accuracy'], 14)

    def test_request_key_cannot_be_reused_for_different_data(self):
        create_report(self.db, self.data)
        with self.assertRaises(ValueError):
            create_report(self.db, {**self.data, 'description': 'Otro contenido ficticio.'})
        self.assertEqual(len(all_reports(self.db)), 1)

    def test_http_zone_csv_and_idempotent_capture(self):
        server = AppServer(('127.0.0.1', 0), self.db, 'test-password')
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def request(path, data=None):
            con = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
            con.request('GET' if data is None else 'POST', path, None if data is None else json.dumps(data),
                        {'Content-Type': 'application/json'})
            response = con.getresponse()
            status, body = response.status, response.read().decode('utf-8-sig')
            con.close()
            return status, body
        try:
            payload = {k: v for k, v in self.data.items() if k != 'evidence'}
            payload.update(consent=True, value_band='medio')
            status, body = request('/api/reports', payload)
            self.assertEqual(status, 201)
            first = json.loads(body)
            self.assertEqual(json.loads(request('/api/reports', payload)[1]), first)
            update_status(self.db, first['id'], 'validado', 'Revisión ficticia.')
            for i in range(2):
                created = create_report(self.db, {**self.data, 'client_request_id': str(i)*48})
                update_status(self.db, created['id'], 'validado', 'Revisión ficticia.')
            query = urlencode({'zone': ZONE, 'family': 'hurto'})
            status, body = request('/api/stats?'+query)
            self.assertEqual(status, 200)
            result = json.loads(body)
            self.assertEqual((result['zone'], result['family'], result['total']), (ZONE, 'hurto', 3))
            status, body = request('/api/export.csv?'+query)
            self.assertEqual(status, 200)
            exported = list(csv.DictReader(io.StringIO(body)))
            self.assertEqual(exported[0]['zona_seleccionada'], ZONE)
            self.assertEqual(exported[0]['familia'], 'hurto')
        finally:
            server.shutdown(); server.server_close(); thread.join()


if __name__ == '__main__':
    unittest.main()


class PublicSessionTests(unittest.TestCase):
    """La web consulta /api/session para armar el menú: no debe responder 401."""

    def test_session_endpoint_reports_state_without_error(self):
        import http.client, json, tempfile, threading
        from pathlib import Path
        from server import AppServer
        from store import init_db
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / 'sesion.sqlite3'); init_db(db, seed=False)
            server = AppServer(('127.0.0.1', 0), db, 'clave-de-prueba-123')
            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            port = server.server_address[1]
            def call(method, path, body=None, cookie=None):
                con = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                headers = {'Content-Type': 'application/json', **({'Cookie': cookie} if cookie else {})}
                con.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
                res = con.getresponse(); data = res.read(); cookie_out = res.getheader('Set-Cookie'); con.close()
                return res.status, json.loads(data), cookie_out
            try:
                self.assertEqual(call('GET', '/api/session')[:2], (200, {'authenticated': False}))
                _, _, set_cookie = call('POST', '/api/login', {'password': 'clave-de-prueba-123'})
                status, data, _ = call('GET', '/api/session', cookie=set_cookie.split(';')[0])
                self.assertEqual(status, 200)
                self.assertTrue(data['authenticated'])
                self.assertEqual(data['role'], 'admin')
            finally:
                server.shutdown(); server.server_close(); thread.join()
