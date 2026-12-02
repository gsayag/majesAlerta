"""Generador reproducible de escenarios. Solo escribe una base nueva y aislada."""
import argparse
import calendar
import hashlib
import json
import random
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from analytics import LIMA, now, BOUNDS
from insights import cell_info, cell_key
from store import init_db, connect
from schema_v4 import GRID_VERSION, event as decision_event

VERSION='scenarios-4.0'

def generate(path, count=10000, months=18, seed=20261129, end='2026-11-29'):
    if not 5000<=count<=20000 or not 12<=months<=24:
        raise ValueError('Usa 5000–20000 reportes y 12–24 meses.')
    target=Path(path).resolve()
    config={'version':VERSION,'count':count,'months':months,'seed':seed,'end':end,'end_hour':12}
    did=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()[:16]
    if target.exists():
        import sqlite3
        with closing(sqlite3.connect(target.as_uri()+'?mode=ro',uri=True)) as con:
            manifest=con.execute('SELECT manifest_json FROM dataset_manifests WHERE id=?',(did,)).fetchone()
            actual=con.execute('SELECT count(*) FROM reports WHERE dataset_id=?',(did,)).fetchone()[0]
        if manifest and actual==count: return {**json.loads(manifest[0]),'reused':True}
        raise ValueError('El destino existe y no coincide. Elige un archivo nuevo; no se sobrescriben datos.')
    stop=datetime.fromisoformat(end).replace(hour=12,tzinfo=LIMA)
    if stop>now(): raise ValueError('La fecha de corte no puede ser futura.')
    mi=stop.year*12+stop.month-1-months
    start=stop.replace(year=mi//12,month=mi%12+1,day=min(stop.day,calendar.monthrange(mi//12,mi%12+1)[1]))
    span=(stop-start).days
    rng=random.Random(seed)
    centers=[(2,2),(3,3),(4,3),(4,4),(5,4),(5,5),(6,2),(3,5),(1,4),(6,5),(2,6),(7,3)]
    manifest={**config,'id':did,'synthetic':True,'start':start.isoformat(),'stop':stop.isoformat(),
        'grid_version':GRID_VERSION,'scenarios':['recurrencia conjunta día/hora','tendencia reciente',
        'hechos graves aislados','captación variable','duplicados candidatos y confirmados',
        'atención demorada','nuevos episodios tras intervención','cambio de patrón en evaluación'],
        'resources':{'provenance':'synthetic','available_units':None,'note':'No se simula disponibilidad operativa real.'},
        'limitations':['Un escenario sintético no representa incidencia real ni valida eficacia de intervención.',
                        'Las etiquetas de escenario son exclusivas para evaluación; no se usan como variables.']}
    init_db(target,seed=False)
    records=[]; histories=[]; truth=[]
    for i in range(count):
        group=rng.choices(range(len(centers)),[15,14,12,10,8,8,7,7,6,5,4,4])[0]
        col,row=centers[group];info=cell_info((col,row))
        subtype=['persona','negocio','vivienda','vehiculo'][group%4]
        age=rng.randrange(span)
        if group in {1,4} and rng.random()<.55: age=rng.randrange(min(100,span))
        day=(stop-timedelta(days=age)).replace(hour=0)
        if group%3==0 and rng.random()<.72:
            day-=timedelta(days=(day.weekday()-rng.choice([4,5]))%7)
        # Los horarios dependen del escenario y cambian en algunas zonas al final.
        peaks={0:(18,23),1:(19,24),2:(8,13),3:(0,5)}
        lo,hi=peaks[group%4]
        if group==10 and age<50: lo,hi=12,17
        hour=rng.randrange(lo,hi) if rng.random()<.78 else rng.randrange(24)
        occurred=day.replace(hour=hour,minute=rng.randrange(60))
        if occurred<start: occurred=start+timedelta(hours=rng.randrange(20))
        if occurred>stop: occurred=stop-timedelta(minutes=rng.randrange(1,600))
        created=min(stop,occurred+timedelta(minutes=rng.choice([5,15,40,120,900,3000])))
        rid=f'SYN-{did[:8]}-{i+1:05d}'
        injury=int(rng.random()<(.10 if group in {0,4} else .025))
        weapon=int(rng.random()<(.22 if subtype=='persona' else .08))
        force='violencia' if injury else 'amenaza' if weapon else rng.choices(['sin_violencia','amenaza','violencia'],[75,18,7])[0]
        value=rng.choices(['bajo','medio','alto','muy_alto'],[45,35,17,3])[0]
        status=rng.choices(['validado','cerrado','recibido','descartado'],[60,23,15,2])[0]
        review=min(stop,created+timedelta(minutes=rng.randrange(10,1440)))
        area='Serenazgo / coordinación PNP' if force!='sin_violencia' else 'Equipo de revisión y coordinación vecinal'
        attended=created+timedelta(hours=rng.choice([1,3,12,48,96]))
        resolved=attended+timedelta(hours=rng.randrange(2,120))
        attention='closed' if resolved<stop and rng.random()<.75 else 'attending' if attended<stop and rng.random()<.6 else 'pending'
        lat=info['lat']+rng.gauss(0,.0008);lng=info['lng']+rng.gauss(0,.0008)
        duplicate=None
        if records and rng.random()<.035:
            prior=rng.choice([r for r in records[-min(150,len(records)):] if r['status'] not in {'duplicado','descartado'}] or records[:1])
            lat,lng,occurred,subtype=prior['lat'],prior['lng'],datetime.fromisoformat(prior['occurred_at']),prior['subtype']
            if rng.random()<.6: status='duplicado';duplicate=prior['id']
            truth.append((rid,'duplicate_candidate',prior['id']))
            created=min(stop,max(created,occurred+timedelta(minutes=5)))
            review=min(stop,created+timedelta(minutes=30))
            attended=created+timedelta(hours=3);resolved=attended+timedelta(hours=12)
            attention='closed' if resolved<stop else 'attending' if attended<stop else 'pending'
        cell=cell_info(cell_key({'lat':lat,'lng':lng}))['name']
        r={'id':rid,'tracking':hashlib.sha256((rid+str(seed)).encode()).hexdigest()[:24].upper(),
           'subtype':subtype,'occurred_at':occurred.isoformat(),'created_at':created.isoformat(),'lat':lat,'lng':lng,
           'description':'Escenario sintético reproducible. No corresponde a un hecho ni persona real.',
           'weapon':weapon,'injury':injury,'status':status,'synthetic':1,'duplicate_of':duplicate,
           'value_band':value,'force':force,'circumstances':json.dumps(['dos_o_mas'] if rng.random()<.15 else []),
           'value_basis_year':occurred.year,'location_accuracy':round(rng.uniform(4,65),1),'location_source':'demo',
           'cell_id':cell,'grid_version':GRID_VERSION,'dataset_id':did,'attention_status':attention,'assigned_area':area,
           'attended_at':attended.isoformat() if attention!='pending' else None,
           'resolved_at':resolved.isoformat() if attention=='closed' else None,
           'due_at':(created+timedelta(hours=24 if injury or weapon else 72)).isoformat(),
           'context_json':json.dumps({'provenance':'synthetic','weather':'unknown','visibility':'unknown',
                                    'infrastructure_observation':'Sin inspección registrada'})}
        records.append(r)
        histories.append((rid,'recibido',created.isoformat(),'Recepción sintética.','generator'))
        if status!='recibido': histories.append((rid,status,review.isoformat(),'Verificación simulada.','generator'))
        truth.append((rid,'scenario',str(group)))
    # Insertar en orden conserva referencias a duplicados previamente generados.
    with connect(target) as con:
        con.execute('CREATE TABLE scenario_truth(report_id TEXT,kind TEXT,value TEXT)')
        fields=list(records[0])
        con.executemany('INSERT INTO reports('+','.join(fields)+') VALUES ('+','.join('?' for _ in fields)+')',
                        [[r[k] for k in fields] for r in records])
        con.executemany('INSERT INTO history(report_id,status,timestamp,note,actor) VALUES (?,?,?,?,?)',histories)
        con.executemany('INSERT INTO scenario_truth VALUES (?,?,?)',truth)
        con.execute('INSERT INTO coverage(zone,start_date,end_date,source,note,actor,created_at) VALUES (?,?,?,?,?,?,?)',
                    ('all',start.date().isoformat(),stop.date().isoformat(),'demo','Intervalo sintético del generador '+did,'generator',stop.isoformat()))
        for n,(col,row) in enumerate(centers):
            zone=cell_info((col,row))['name']; a=(stop-timedelta(days=45+n*7)).date(); b=a+timedelta(days=13)
            cur=con.execute('INSERT INTO actions(zone,title,responsible,schedule,band,start_date,end_date,status,source,notes,created_at,updated_at,actual_started_at,actual_finished_at,policy_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (zone,'Inspección y coordinación preventiva · escenario '+str(n+1),'Equipo ficticio de evaluación','Según acta sintética','all',a.isoformat(),b.isoformat(),'ejecutada','manual','Intervención simulada; no demuestra efecto causal.',a.isoformat(),b.isoformat(),a.isoformat(),b.isoformat(),'synthetic-scenario'))
            decision_event(con,'action',cur.lastrowid,'generator','synthetic_execution',{}, {'status':'ejecutada','synthetic':True},b.isoformat())
        manifest['reports_hash']=hashlib.sha256(json.dumps(records,sort_keys=True).encode()).hexdigest()
        con.execute('INSERT INTO dataset_manifests VALUES (?,?)',(did,json.dumps(manifest,ensure_ascii=False)))
    return manifest

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',required=True);parser.add_argument('--count',type=int,default=10000)
    parser.add_argument('--months',type=int,default=18);parser.add_argument('--seed',type=int,default=20261129)
    parser.add_argument('--end',default='2026-11-29')
    args=parser.parse_args()
    print(json.dumps(generate(args.db,args.count,args.months,args.seed,args.end),ensure_ascii=False,indent=2))
