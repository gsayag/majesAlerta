import http.client
import json
import math
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import operations
from analytics import LIMA
from forecasting import fit_poisson, predict, interval, prepare_events, counts_asof, train_and_validate, forecast
from intelligence import analyze_zones, reactive_signals, coverage_summary, quality_report, public_analysis
from store import init_db, connect, all_reports, create_action
from server import AppServer
from maintenance import backup_database, inspect_database
from test_demo import record

CLOCK = datetime(2026, 11, 29, 12, tzinfo=LIMA)
ZONE = 'Celda E4'
SCOPE = {'subtype': 'all', 'band': 'all', 'family': 'all'}


def coverage(source='demo'):
    return [{'zone': 'all', 'start_date': (CLOCK.date()-timedelta(days=100)).isoformat(),
             'end_date': CLOCK.date().isoformat(), 'source': source}]


class IntelligenceTests(unittest.TestCase):
    def test_missing_records_do_not_imply_coverage(self):
        result = coverage_summary([], CLOCK.date()-timedelta(days=6), CLOCK.date())
        self.assertEqual(result['status'], 'unknown')
        self.assertEqual(result['observed_days'], 0)
        self.assertEqual(coverage_summary(coverage(), CLOCK.date()-timedelta(days=6), CLOCK.date(), allow_demo=False)['status'], 'unknown')

    def test_reactive_pending_alert_is_provisional_and_discarded_does_not_alert(self):
        row = record('new', event=CLOCK-timedelta(hours=2), created_at=(CLOCK-timedelta(hours=1)).isoformat(),
                     injury=True, status='recibido')
        result = reactive_signals([row], CLOCK)
        self.assertEqual(result[0]['kind'], 'reactive')
        self.assertTrue(result[0]['evidence']['provisional'])
        self.assertEqual(reactive_signals([{**row, 'status': 'descartado'}], CLOCK), [])

    def test_prevention_uses_complete_weeks_and_ignores_today(self):
        rows = [record(str(i), event=CLOCK-timedelta(days=offset)) for i, offset in enumerate([1,2,3,8,9,10])]
        rows += [record('today'+str(i), event=CLOCK) for i in range(20)]
        result = analyze_zones(rows, clock=CLOCK, coverage=coverage())
        profile = result['profiles'][0]
        self.assertEqual(profile['count'], 6)
        self.assertEqual(profile['recurrent_weeks'], 2)
        self.assertTrue(any(s['kind']=='preventive' for s in result['signals']))

    def test_anomaly_needs_coverage_and_history(self):
        rows = [record('h'+str(i), event=CLOCK-timedelta(days=8+i%20)) for i in range(8)]
        rows += [record('r'+str(i), event=CLOCK-timedelta(days=1)) for i in range(12)]
        self.assertFalse(analyze_zones(rows, clock=CLOCK)['profiles'][0]['anomaly'])
        result = analyze_zones(rows, clock=CLOCK, coverage=coverage())
        self.assertTrue(result['profiles'][0]['anomaly'])
        self.assertTrue(any(s['kind']=='anomaly' for s in result['signals']))

    def test_public_view_never_includes_sparse_weekly_or_previous_counts(self):
        rows = [record(str(i), event=CLOCK-timedelta(days=1)) for i in range(4)]
        rows += [record('old', event=CLOCK-timedelta(days=9))]
        result = public_analysis(analyze_zones(rows, 7, clock=CLOCK), {ZONE})
        self.assertNotIn('weeks', result['profiles'][0])
        self.assertIsNone(result['comparisons'][0]['previous'])
        self.assertEqual(result['signals'], [])

    def test_duplicates_across_midnight_are_quality_candidates(self):
        a = CLOCK.replace(hour=23, minute=55)-timedelta(days=2)
        b = a+timedelta(minutes=10)
        result = quality_report([record('a', event=a), record('b', event=b)])
        self.assertEqual(result['duplicate_pairs'], 1)

    def test_review_state_is_reconstructed_at_prediction_time(self):
        row = record('r', event=CLOCK-timedelta(days=3), created_at=(CLOCK-timedelta(days=2)).isoformat(), status='validado')
        history = [{'report_id': 'r', 'status': 'recibido', 'timestamp': row['created_at']},
                   {'report_id': 'r', 'status': 'validado', 'timestamp': (CLOCK-timedelta(hours=1)).isoformat()}]
        events = prepare_events([row], history)
        self.assertEqual(sum(counts_asof(events, CLOCK-timedelta(days=1), SCOPE).values()), 0)
        self.assertEqual(sum(counts_asof(events, CLOCK, SCOPE).values()), 1)

    def test_poisson_intercept_recovers_sample_mean(self):
        model = fit_poisson([[1]]*4, [0,1,2,3])
        self.assertAlmostEqual(predict(model['coefficients'], [1]), 1.5, places=4)
        self.assertTrue(model['converged'])
        self.assertEqual(interval(2,0), (0,4))


class OperationalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name)/'test.sqlite3')
        with patch('store.now', return_value=CLOCK):
            init_db(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_alerts_are_idempotent_and_human_decisions_survive_refresh(self):
        signal = {'key': 'stable', 'zone': ZONE, 'kind': 'preventive', 'severity': 'media', 'title': 'Recurrencia',
                  'evidence': {'count': 8}, 'recommendation': 'Revisar el patrón'}
        operations.sync_alerts(self.db, [signal], CLOCK)
        operations.sync_alerts(self.db, [signal], CLOCK+timedelta(minutes=5))
        alerts = operations.list_alerts(self.db)
        self.assertEqual(len(alerts), 1)
        operations.update_alert(self.db, {'id': alerts[0]['id'], 'status': 'dismissed', 'note': 'Se revisó el contexto.'}, 'revisor')
        operations.sync_alerts(self.db, [signal], CLOCK+timedelta(minutes=10))
        self.assertEqual(operations.list_alerts(self.db)[0]['status'], 'dismissed')
        operations.sync_alerts(self.db, [], CLOCK+timedelta(minutes=15))
        self.assertEqual(operations.list_alerts(self.db)[0]['signal_present'], 0)

    def test_pending_signal_expires_without_erasing_history(self):
        signal = {'key': 'temporary', 'zone': ZONE, 'kind': 'reactive', 'severity': 'alta', 'title': 'Reporte',
                  'evidence': {}, 'recommendation': 'Revisar'}
        operations.sync_alerts(self.db, [signal], CLOCK)
        operations.sync_alerts(self.db, [], CLOCK+timedelta(days=1))
        self.assertEqual(operations.list_alerts(self.db)[0]['status'], 'new')
        self.assertEqual(operations.list_alerts(self.db)[0]['signal_present'],0)

    def test_backup_is_consistent_and_never_overwrites(self):
        destination = Path(self.tmp.name)/'backup.sqlite3'
        result = backup_database(self.db, destination)
        self.assertEqual(result['integrity'], 'ok')
        self.assertEqual(inspect_database(destination)['tables']['reports'], 180)
        with self.assertRaises(ValueError):
            backup_database(self.db, destination)
        with self.assertRaises(ValueError):
            backup_database(self.db, self.db)

    def test_training_is_temporal_and_synthetic_cannot_be_approved(self):
        rows, history, cov = operations.load(self.db)
        model = train_and_validate(rows, history, cov, CLOCK)
        self.assertEqual(len(model['evaluation']['folds']), 3)
        for fold in model['evaluation']['folds']:
            self.assertLess(fold['train_end'], fold['test_start'])
            self.assertTrue(math.isfinite(fold['model']['mae']))
        self.assertFalse(model['eligible'])
        self.assertFalse(model['gates']['real_data'])
        with connect(self.db) as con:
            mid = con.execute('INSERT INTO model_runs(scope_json,status,result_json,actor,created_at) VALUES (?,?,?,?,?)',
                              (json.dumps(SCOPE), 'experimental', json.dumps({**model,'eligible':True}), 'test', CLOCK.isoformat())).lastrowid
        with self.assertRaises(ValueError):
            operations.approve_model(self.db, mid, 'admin')
        model['id'] = mid
        result = forecast(model, rows, history, CLOCK)
        for series in result['zones'].values():
            self.assertEqual(len(series), 7)
            self.assertGreater(series[0]['date'], CLOCK.date().isoformat())
            self.assertTrue(all(p['lower'] <= p['upper'] and p['expected'] >= 0 for p in series))

    def test_no_training_without_declared_coverage(self):
        rows, history, _ = operations.load(self.db)
        with self.assertRaisesRegex(ValueError, 'cobertura'):
            train_and_validate(rows, history, [], CLOCK)

    def test_prediction_run_is_persisted_and_reused(self):
        rows, history, cov = operations.load(self.db)
        model = train_and_validate(rows, history, cov, CLOCK)
        with connect(self.db) as con:
            model['id'] = con.execute('INSERT INTO model_runs(scope_json,status,result_json,actor,created_at) VALUES (?,?,?,?,?)',
                                      (json.dumps(SCOPE), 'experimental', json.dumps(model), 'test', CLOCK.isoformat())).lastrowid
        first = operations.prediction_snapshot(self.db, model, rows, history, CLOCK)
        second = operations.prediction_snapshot(self.db, model, rows, history, CLOCK+timedelta(minutes=15))
        self.assertEqual(first['prediction_id'], second['prediction_id'])
        third=operations.prediction_snapshot(self.db,model,rows,history,CLOCK+timedelta(hours=1))
        self.assertNotEqual(first['prediction_id'],third['prediction_id'])

    def test_accounts_and_roles_are_enforced_on_http_routes(self):
        operations.create_user(self.db, 'revisor', 'Password-de-prueba-123', 'reviewer', 'admin')
        self.assertIsNone(operations.authenticate(self.db, 'revisor', 'incorrecta'))
        self.assertEqual(operations.authenticate(self.db, 'revisor', 'Password-de-prueba-123')['role'], 'reviewer')
        server = AppServer(('127.0.0.1', 0), self.db, 'demo-password')
        worker = threading.Thread(target=server.serve_forever, daemon=True);worker.start()
        def request(path, payload=None, cookie=None):
            con = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
            headers = {'Content-Type': 'application/json'}
            if cookie: headers['Cookie'] = cookie
            con.request('GET' if payload is None else 'POST', path, body=None if payload is None else json.dumps(payload), headers=headers)
            res = con.getresponse();status, data, session = res.status, json.loads(res.read()), res.getheader('Set-Cookie');con.close()
            return status, data, session
        try:
            status, _, _ = request('/api/admin/intelligence')
            self.assertEqual(status, 401)
            status, _, session = request('/api/login', {'username':'revisor','password':'Password-de-prueba-123'})
            self.assertEqual(status, 200);cookie=session.split(';')[0]
            self.assertEqual(request('/api/admin/models/train', {}, cookie)[0], 403)
            self.assertEqual(request('/api/admin/coverage', {}, cookie)[0], 403)
            self.assertEqual(request('/api/admin/users', cookie=cookie)[0], 403)
            self.assertEqual(request('/api/admin/backup', cookie=cookie)[0], 403)
            status, page, _ = request('/api/admin/reports?limit=1&offset=0', cookie=cookie)
            self.assertEqual(status, 200)
            self.assertEqual(len(page['reports']), 1)
            self.assertTrue(page['has_more'])
            second = request('/api/admin/reports?limit=1&offset=1', cookie=cookie)[1]
            self.assertNotEqual(page['reports'][0]['id'], second['reports'][0]['id'])
            self.assertEqual(request('/api/admin/reports?limit=999', cookie=cookie)[0], 400)
            status, data, _ = request('/api/admin/intelligence', cookie=cookie)
            self.assertEqual(status, 200)
            self.assertEqual(data['actor']['role'], 'reviewer')
        finally:
            server.shutdown();server.server_close();worker.join()


if __name__ == '__main__':
    unittest.main()
