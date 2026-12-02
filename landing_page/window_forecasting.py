"""Gamma-Poisson por celda, día y hora, con regularización mediante referencia compartida.

Probabilidades de reportes revisados, no de todos los delitos. El prior y la
evaluación son explícitos; los resultados sintéticos nunca son operativos.
"""
import math
from bisect import bisect_left
from collections import Counter
from datetime import timedelta
from statistics import mean
from analytics import VALID_STATUSES

VERSION='gamma-poisson-window-1'
HORIZONS=(3,6,12,24)

def known_counts(events,origin,scope):
    counts=Counter()
    end=origin.replace(minute=0,second=0,microsecond=0)
    for r in events:
        if r['_created']>=origin or r['_occurred']>=end:continue
        i=bisect_left(r['_times'],origin)-1
        if i<0:continue
        state=r['_states'][i]
        if state['status'] not in VALID_STATUSES:continue
        if scope.get('subtype','all')!='all' and r['subtype']!=scope['subtype']:continue
        if scope.get('family','all')!='all' and state['_family']!=scope['family']:continue
        if scope.get('band','all')!='all' and r['_occurred'].hour//6!=int(scope['band']):continue
        counts[r['_zone'],r['_occurred'].date().isoformat(),r['_occurred'].hour]+=1
    return counts

def fit(events,origin,scope,zones,start,prior=2):
    by_date=known_counts(events,origin,scope);counts=Counter();pooled=Counter();exposure=Counter()
    for (z,date,hour),n in by_date.items():
        from datetime import date as date_type
        weekday=date_type.fromisoformat(date).weekday()
        counts[z,weekday,hour]+=n;pooled[weekday,hour]+=n
    t=start.replace(minute=0,second=0,microsecond=0)
    end=origin.replace(minute=0,second=0,microsecond=0)
    while t<end:
        if scope.get('band','all')=='all' or t.hour//6==int(scope['band']):exposure[t.weekday(),t.hour]+=1
        t+=timedelta(hours=1)
    posterior={}
    for z in zones:
        values=[]
        for weekday in range(7):
            for hour in range(24):
                e=exposure[weekday,hour];base=pooled[weekday,hour]/max(1,e*len(zones))
                values.append([counts[z,weekday,hour]+prior*base,e+prior])
        posterior[z]=values
    return {'version':VERSION,'trained_at':origin.isoformat(),'start':start.isoformat(),'prior_exposure':prior,
            'scope':scope,'posterior':posterior,'meaning':'Reportes revisados por celda y ventana futura; regularización compartida, sin variables personales.'},by_date

def estimate(model,zone,start,hours):
    from forecasting import interval
    end=start+timedelta(hours=hours);t=start;mu=0;extra=0;log_zero=0
    while t<end:
        stop=min(end,t.replace(minute=0,second=0,microsecond=0)+timedelta(hours=1))
        fraction=(stop-t).total_seconds()/3600
        a,b=model['posterior'][zone][t.weekday()*24+t.hour]
        mu+=a/b*fraction;extra+=a/b**2*fraction**2
        log_zero-=a*math.log1p(fraction/b)
        t=stop
    lo,hi=interval(mu,extra/(mu*mu) if mu else 0)
    return {'zone':zone,'start':start.isoformat(),'end':end.isoformat(),'horizon_hours':hours,
        'expected':round(mu,4),'probability_any':round(-math.expm1(log_zero),5),'lower':lo,'upper':hi,
        'interval_method':'Aproximación por momentos para la suma; no intervalo exacto conjunto.',
        'target':'Al menos un reporte revisado en esta celda y ventana; no todos los delitos.'}

def train(events,scope,zones,start,clock):
    truth=known_counts(events,clock,scope);evaluations={}
    trials={h:[] for h in HORIZONS}
    for lag in range(7,35):
        origin=(clock-timedelta(days=lag)).replace(hour=(lag%4)*6,minute=0,second=0,microsecond=0)
        model,known=fit(events,origin,scope,zones,start)
        for h in HORIZONS:
            for zone in zones:
                prediction=estimate(model,zone,origin,h);actual=0;base=0
                for i in range(h):
                    target=origin+timedelta(hours=i)
                    actual+=truth[zone,target.date().isoformat(),target.hour]
                    base+=mean(known[zone,(target-timedelta(days=7*j)).date().isoformat(),target.hour] for j in range(1,5))
                trials[h].append((actual,prediction,base))
    for h,items in trials.items():
        positive=sum(y>0 for y,_,_ in items)
        brier=mean((p['probability_any']-int(y>0))**2 for y,p,_ in items)
        base_brier=mean((-math.expm1(-b)-int(y>0))**2 for y,_,b in items)
        calibration=[]
        for bucket in range(5):
            values=[(p['probability_any'],int(y>0)) for y,p,_ in items if min(4,int(p['probability_any']*5))==bucket]
            if values:calibration.append({'range':[bucket/5,(bucket+1)/5],'n':len(values),'predicted':round(mean(p for p,_ in values),4),'observed':round(mean(y for _,y in values),4)})
        evaluations[str(h)]={'n':len(items),'positive':positive,'mae':round(mean(abs(p['expected']-y) for y,p,_ in items),4),
            'cell_positive':{z:sum(y>0 for y,p,_ in items if p['zone']==z) for z in zones},
            'baseline_mae':round(mean(abs(b-y) for y,_,b in items),4),'brier':round(brier,5),'baseline_brier':round(base_brier,5),
            'coverage_percent':round(mean(p['lower']<=y<=p['upper'] for y,p,_ in items)*100,1),
            'mean_width':round(mean(p['upper']-p['lower'] for _,p,_ in items),3),'calibration':calibration,
            'support':positive>=30 and len(items)>=100,'beats_probability_baseline':brier<base_brier}
    model,_=fit(events,clock,scope,zones,start)
    model['evaluation']=evaluations
    model['limitations']=['Prior compartido de dos exposiciones; regularización declarada, no causalidad.',
        'Veintiocho orígenes temporales con distintas horas: evaluación exploratoria, no validación de campo.',
        'La probabilidad se refiere a reportes revisados; captación desigual afecta su interpretación.']
    return model

def project(model,origin,zone='all',experimental=True):
    if zone=='all':return {'available':False,'reason':'Selecciona una celda para consultar probabilidades de ventanas; no se suman probabilidades entre celdas.'}
    if zone not in model['posterior']:return {'available':False,'reason':'Celda no representada.'}
    values=[]
    for h in HORIZONS:
        evaluation=model['evaluation'][str(h)]
        enabled=evaluation['support'] and evaluation['beats_probability_baseline'] and evaluation.get('cell_positive',{}).get(zone,0)>=5
        values.append({**estimate(model,zone,origin,h),'available':enabled,
            'reason':'Evaluación exploratoria suficiente para mostrar el ensayo.' if enabled else 'Faltan casos positivos de esta celda (mínimo piloto: 5 ventanas), muestra global o mejora frente a la referencia; no se publica el porcentaje.',
            'evaluation':evaluation,'experimental':experimental})
    return {'available':True,'version':model['version'],'series':values,'limitations':model['limitations']}
