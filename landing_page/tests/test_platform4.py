import hashlib
import http.client
import json
import tempfile
import threading
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from analytics import LIMA,critical_reasons
from decision_engine import temporal_windows,in_window,prevention
from intelligence import analyze_zones,reactive_signals
from forecasting import fit_poisson
from generate_demo import generate
from server import AppServer
from store import init_db,connect,create_action,update_action
import operations
import actions

CLOCK=datetime(2026,11,29,12,tzinfo=LIMA)
def report(i,t,**more):
    return dict(id=str(i),subtype='persona',status='validado',occurred_at=t.isoformat(),created_at=t.isoformat(),
        lat=-16.357,lng=-72.187,weapon=True,injury=False,value_band='bajo',force='sin_dato',synthetic=1,**more)

class DecisionTests(unittest.TestCase):
    def test_weapon_alone_triggers_provisional_alert(self):
        r=report(1,CLOCK-timedelta(minutes=10));r['status']='recibido'
        self.assertTrue(critical_reasons(r));self.assertTrue(reactive_signals([r],CLOCK)[0]['evidence']['provisional'])

    def test_joint_windows_do_not_combine_unrelated_marginals(self):
        rows=[]
        for week in range(6):
            friday=CLOCK-timedelta(days=2+7*week)
            rows.extend(report(f'{week}-{h}',friday.replace(hour=h,minute=10)) for h in [18,19,20,21])
        windows=temporal_windows(rows)
        self.assertEqual(windows[0]['weekday'],4)
        self.assertGreaterEqual(windows[0]['distinct_weeks'],3)
        self.assertGreaterEqual(windows[0]['count'],12)
        self.assertEqual(temporal_windows(rows[:3]),[])

    def test_window_crossing_midnight_uses_previous_day(self):
        saturday=CLOCK-timedelta(days=1)
        self.assertTrue(in_window(saturday.replace(hour=1),[4],22*60,2*60))
        self.assertFalse(in_window(saturday.replace(hour=23),[4],22*60,2*60))

    def test_experimental_forecast_cannot_raise_priority(self):
        rows=[report(i,CLOCK-timedelta(days=i+1)) for i in range(12)]
        cov=[{'zone':'all','start_date':'2026-01-01','end_date':'2026-11-29','source':'demo'}]
        a=analyze_zones(rows,clock=CLOCK,coverage=cov)
        base=prevention(rows,a,{},clock=CLOCK)
        series={base[0]['zone']:[{'date':'2026-12-01','expected':10000,'baseline':1}]}
        candidate=prevention(rows,a,{}, {'experimental':True,'prediction_id':1},series,CLOCK)
        self.assertEqual(base[0]['priority'],candidate[0]['priority'])

    def test_vectorized_adjustment_matches_independent_optimizer(self):
        try:
            import numpy as np
            from scipy.optimize import minimize
        except ImportError:self.skipTest('Comparación numérica opcional requiere NumPy/SciPy')
        rng=np.random.default_rng(91);x=np.column_stack([np.ones(150),rng.normal(size=(150,2))]);y=rng.poisson(np.exp(x@np.array([.2,.1,-.3])))
        result=fit_poisson(x.tolist(),y.tolist())
        def objective(b):return float((np.exp(x@b)-y*(x@b)).sum()+.5*(b[1:]**2).sum())
        independent=minimize(objective,np.zeros(3),method='BFGS')
        np.testing.assert_allclose(result['coefficients'],independent.x,atol=1e-4)

class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=str(Path(self.tmp.name)/'original.db');init_db(self.db,False)
    def tearDown(self):self.tmp.cleanup()

    def test_human_attention_survives_signal_and_new_episode_is_separate(self):
        s={'key':'anomaly:one','zone':'Celda E4','kind':'anomaly','severity':'alta','title':'Cambio','evidence':{},'recommendation':'Verificar'}
        operations.sync_alerts(self.db,[s],CLOCK);a=operations.list_alerts(self.db)[0]
        operations.update_alert(self.db,{'id':a['id'],'status':'acknowledged','assignee':'Revisor','note':'Se inicia revisión.'},'tester')
        operations.sync_alerts(self.db,[],CLOCK+timedelta(hours=1))
        self.assertEqual(operations.list_alerts(self.db)[0]['status'],'acknowledged')
        operations.update_alert(self.db,{'id':a['id'],'status':'resolved','note':'Se documentó la atención.'},'tester')
        operations.sync_alerts(self.db,[s],CLOCK+timedelta(days=1))
        alerts=operations.list_alerts(self.db)
        self.assertEqual(len(alerts),2);self.assertEqual(alerts[0]['episode'],2)
        events=operations.decision_history(self.db,'alert',str(a['id']))
        self.assertTrue(any(e['after'].get('assignee')=='Revisor' for e in events))

    def test_proposal_is_idempotent_and_execution_is_explicit(self):
        data=actions.validate({'zone':'Celda E4','title':'Revisión del entorno','responsible':'Equipo autorizado'},CLOCK.date())
        data.update(proposal_key='unique-proposal',evidence_json='{"reports":12}')
        a=create_action(self.db,data);b=create_action(self.db,data)
        self.assertEqual(a['id'],b['id']);self.assertEqual(a['status'],'pendiente')
        with self.assertRaises(ValueError):update_action(self.db,a['id'],'ejecutada','Sin realizar')
        for status in ['aprobada','programada','en_ejecucion','ejecutada']:update_action(self.db,a['id'],status,'Documentado por responsable')
        with connect(self.db) as con:
            row=dict(con.execute('SELECT * FROM actions WHERE id=?',(a['id'],)).fetchone())
        self.assertIsNotNone(row['actual_started_at']);self.assertIsNotNone(row['actual_finished_at'])
        self.assertEqual(len(operations.decision_history(self.db,'action',str(a['id']))),5)

    def test_generator_is_reproducible_and_preserves_original(self):
        before=hashlib.sha256(Path(self.db).read_bytes()).hexdigest()
        one=Path(self.tmp.name)/'one.db';two=Path(self.tmp.name)/'two.db'
        first=generate(one,5000,12,19);second=generate(two,5000,12,19)
        self.assertEqual(first['reports_hash'],second['reports_hash'])
        self.assertTrue(generate(one,5000,12,19)['reused'])
        self.assertEqual(before,hashlib.sha256(Path(self.db).read_bytes()).hexdigest())
        with connect(one) as con:
            self.assertEqual(con.execute('SELECT count(*),sum(synthetic) FROM reports').fetchone()[0],5000)
            self.assertEqual(con.execute('SELECT count(*) FROM cells').fetchone()[0],72)
            bad=con.execute('SELECT count(*) FROM reports WHERE occurred_at>created_at OR (resolved_at IS NOT NULL AND resolved_at<attended_at)').fetchone()[0]
            self.assertEqual(bad,0)

    def test_http_dataset_selection_and_unknown_dataset_rejected(self):
        other=str(Path(self.tmp.name)/'other.db');init_db(other,True)
        server=AppServer(('127.0.0.1',0),self.db,'password',{'expanded':other})
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            for dataset,total,status in [('current',0,200),('expanded',None,200),('unknown',None,400)]:
                c=http.client.HTTPConnection('127.0.0.1',server.server_address[1],timeout=10)
                c.request('GET','/api/stats?dataset='+dataset);r=c.getresponse();body=json.loads(r.read());c.close()
                self.assertEqual(r.status,status)
                if total is not None:self.assertEqual(body['total'],total)
        finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()
