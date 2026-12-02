"""Regresión Poisson regularizada y validación temporal, solo biblioteca estándar.

El entrenamiento es explícito y sus artefactos JSON son inspeccionables. Ningún
modelo entrenado con datos ficticios puede aprobarse para uso operativo.
"""
import math
import hashlib
import json
from collections import Counter
from bisect import bisect_left
from datetime import datetime, timedelta
from statistics import mean

from analytics import VALID_STATUSES, parse_time, now
from insights import cell_info, cell_key
from intelligence import scoped_rows, coverage_summary, fingerprint

VERSION = 'poisson-3.0'
FEATURES = ['intercepto', 'rezago_1d', 'rezago_7d', 'media_7d', 'media_28d', 'media_vecinas_7d', 'dia_seno', 'dia_coseno']


def metadata_hash(records):
    return hashlib.sha256(json.dumps(records, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def prepare_events(rows, history):
    from legal import family as legal_family
    histories = {}
    for h in history: histories.setdefault(h['report_id'], []).append(h)
    result=[]
    for row in rows:
        states=sorted(histories.get(row['id'],[]),key=lambda h:parse_time(h['timestamp']))
        legal=None;prepared=[]
        for h in states:
            legal=h.get('legal_class') or legal
            prepared.append({**h,'_family':legal_family({**row,'legal_class':legal})})
        result.append({**row,'_states':prepared,'_times':[parse_time(h['timestamp']) for h in prepared],
            '_created':parse_time(row['created_at']),'_occurred':parse_time(row['occurred_at']),
            '_zone':row.get('cell_id') or cell_info(cell_key(row))['name'],
            '_family':legal_family(row)})
    return result


def counts_asof(events, at, scope):
    """Reconstrucción bitemporal; clasificaciones y fechas se preparan una vez."""
    result=Counter()
    for r in events:
        if r['_created']>=at or r['_occurred']>=at:continue
        i=bisect_left(r['_times'],at)-1
        if i>=0:state=r['_states'][i]
        elif r.get('synthetic',1) and not r['_states']:state={'status':r['status'],'_family':r['_family']}
        else:continue
        if state['status'] not in VALID_STATUSES:continue
        if scope.get('subtype','all')!='all' and scope['subtype']!=r['subtype']:continue
        if scope.get('band','all')!='all' and int(scope['band'])!=r['_occurred'].hour//6:continue
        if scope.get('family','all')!='all' and scope['family']!=state['_family']:continue
        result[r['_zone'],r['_occurred'].date()]+=1
    return result


def features(counts, zone, day, zones):
    def lag(z, days):
        return counts[z, day-timedelta(days=days)]
    neighbours = [z for z in zones if z != zone and abs(zones[z][0]-zones[zone][0]) <= 1 and abs(zones[z][1]-zones[zone][1]) <= 1]
    adjacent = mean([lag(z, i) for z in neighbours for i in range(1, 8)]) if neighbours else 0
    raw = [lag(zone, 1), lag(zone, 7), mean([lag(zone, i) for i in range(1, 8)]),
           mean([lag(zone, i) for i in range(1, 29)]), adjacent]
    return [1.0]+[math.log1p(v) for v in raw]+[math.sin(day.weekday()*math.tau/7), math.cos(day.weekday()*math.tau/7)]


def solve(matrix, vector):
    a = [list(row)+[value] for row, value in zip(matrix, vector)]
    for col in range(len(vector)):
        pivot = max(range(col, len(vector)), key=lambda i: abs(a[i][col]))
        a[col], a[pivot] = a[pivot], a[col]
        if abs(a[col][col]) < 1e-10:
            raise ValueError('La matriz de entrenamiento es singular.')
        divisor = a[col][col]
        a[col] = [v/divisor for v in a[col]]
        for row in range(len(vector)):
            if row == col:
                continue
            factor = a[row][col]
            a[row] = [x-factor*y for x, y in zip(a[row], a[col])]
    return [row[-1] for row in a]


def fit_poisson(xs, ys, regularization=1.0, nb_alpha=0):
    if not xs or sum(ys) == 0:
        raise ValueError('No hay eventos suficientes en el entrenamiento.')
    try:
        import numpy as np
    except ImportError:
        np=None
    if np is not None:
        try:
            from threadpoolctl import threadpool_limits
        except ImportError:
            return fit_vectorized(xs,ys,regularization,nb_alpha,np)
        with threadpool_limits(limits=1,user_api='blas'):
            return fit_vectorized(xs,ys,regularization,nb_alpha,np)
    p = len(xs[0])
    coefficients = [math.log(max(.001, mean(ys)))]+[0.0]*(p-1)
    # Observaciones con X idéntica comparten suficientes estadísticos exactos.
    groups={}
    for row,y in zip(xs,ys):
        key=tuple(row)
        if key not in groups:groups[key]=[0,0,0]
        g=groups[key];g[0]+=1;g[1]+=y;g[2]+=y*y
    grouped=[(row,*g) for row,g in groups.items()]
    def objective(beta):
        total=regularization*sum(b*b for b in beta[1:])/2
        for row,n,y,_ in grouped:
            eta=max(-12,min(8,sum(b*x for b,x in zip(beta,row))));mu=math.exp(eta)
            total+=((y+n/nb_alpha)*math.log1p(nb_alpha*mu)-y*eta) if nb_alpha else n*mu-y*eta
        return total
    converged = False
    for iteration in range(40):
        gradient = [regularization*b if j else 0 for j, b in enumerate(coefficients)]
        hessian = [[regularization if j == k and j else 1e-6 if j == k else 0 for k in range(p)] for j in range(p)]
        for row, n,y,_ in grouped:
            mu = predict(coefficients, row)
            denom=1+nb_alpha*mu
            for j in range(p):
                gradient[j] += (n*mu-y)*row[j]/denom
                for k in range(p):
                    hessian[j][k] += n*mu*row[j]*row[k]/denom
        step = solve(hessian, gradient)
        before = objective(coefficients)
        scale = 1.0
        for _ in range(20):
            candidate = [b-scale*d for b, d in zip(coefficients, step)]
            if objective(candidate) <= before+1e-8:
                break
            scale /= 2
        else:
            break
        coefficients = candidate
        if max(abs(scale*d) for d in step) < 1e-5:
            converged = True
            break
    predicted=[(n,y,sq,predict(coefficients,row)) for row,n,y,sq in grouped]
    dispersion = nb_alpha or max(0, min(10, sum(sq-2*mu*y+n*mu*mu-n*mu for n,y,sq,mu in predicted)/max(1e-6, sum(n*mu*mu for n,_,_,mu in predicted))))
    return {'coefficients': coefficients, 'dispersion': dispersion, 'converged': converged,
            'iterations': iteration+1, 'regularization': regularization,'grouped_rows':len(grouped),
            'distribution':'NB2 con dispersión de entrenamiento' if nb_alpha else 'Poisson'}

def probability_any(mu, dispersion=0):
    return 1-(1+dispersion*mu)**(-1/dispersion) if dispersion>1e-8 else -math.expm1(-mu)

def fit_vectorized(xs,ys,regularization,alpha,np):
    """Mismo objetivo y gradiente; NumPy es una aceleración opcional, no un modelo distinto."""
    x=np.asarray(xs,dtype=float);y=np.asarray(ys,dtype=float);p=x.shape[1]
    beta=np.zeros(p);beta[0]=math.log(max(.001,float(y.mean())))
    ridge=np.ones(p)*regularization;ridge[0]=0;converged=False
    def objective(b):
        eta=np.clip(x@b,-12,8);mu=np.exp(eta)
        loss=(y+1/alpha)*np.log1p(alpha*mu)-y*eta if alpha else mu-y*eta
        return float(loss.sum()+.5*(ridge*b*b).sum())
    for iteration in range(40):
        mu=np.exp(np.clip(x@beta,-12,8));denom=1+alpha*mu
        gradient=x.T@((mu-y)/denom)+ridge*beta
        hessian=(x.T*(mu/denom))@x+np.diag(ridge+1e-6)
        step=np.linalg.solve(hessian,gradient);before=objective(beta);scale=1.0
        for _ in range(20):
            candidate=beta-scale*step
            if objective(candidate)<=before+1e-8:break
            scale/=2
        else:break
        beta=candidate
        if float(np.abs(scale*step).max())<1e-5:converged=True;break
    mu=np.exp(np.clip(x@beta,-12,8))
    dispersion=alpha or max(0,min(10,float((((y-mu)**2-mu).sum())/max(1e-6,float((mu*mu).sum())))))
    return {'coefficients':beta.tolist(),'dispersion':dispersion,'converged':converged,'iterations':iteration+1,
            'regularization':regularization,'distribution':'NB2 con dispersión de entrenamiento' if alpha else 'Poisson',
            'implementation':'numpy-optional','training_rows':len(ys)}


def predict(coefficients, row):
    return math.exp(max(-12, min(8, sum(b*x for b, x in zip(coefficients, row)))))


def interval(mu, dispersion=0, level=.8):
    """Cuantiles de conteo Poisson/NB; la dispersión se estima solo en entrenamiento."""
    if mu <= 0:
        return 0, 0
    if mu > 300:
        width = 1.282*math.sqrt(mu+dispersion*mu*mu)
        return max(0, math.floor(mu-width)), math.ceil(mu+width)
    shape = 1/dispersion if dispersion > 1e-8 else None
    probability = math.exp(-mu) if shape is None else (shape/(shape+mu))**shape
    cumulative = probability
    lower, upper = None, None
    for k in range(10000):
        if lower is None and cumulative >= (1-level)/2:
            lower = k
        if cumulative >= 1-(1-level)/2:
            upper = k
            break
        probability *= mu/(k+1) if shape is None else (k+shape)/(k+1)*mu/(shape+mu)
        cumulative += probability
    return lower or 0, upper if upper is not None else 9999


def seasonal(counts, zone, day):
    return mean([counts[zone, day-timedelta(days=7*i)] for i in range(1, 5)])


def metrics(actual, predicted):
    n = len(actual)
    return {'n': n, 'mae': round(mean(abs(a-b) for a, b in zip(actual, predicted)), 4),
            'rmse': round(math.sqrt(mean((a-b)**2 for a, b in zip(actual, predicted))), 4),
            'poisson_deviance': round(mean(2*(a*math.log(a/max(b, 1e-8))-(a-b)) if a else 2*b for a, b in zip(actual, predicted)), 4)}


def train_and_validate(rows, history, coverage, clock=None, scope=None, progress=None):
    progress=progress or (lambda message:None)
    progress('Preparando disponibilidad histórica y cobertura')
    clock = clock or now()
    scope = scope or {'subtype': 'all', 'band': 'all', 'family': 'all'}
    end = clock.replace(hour=0, minute=0, second=0, microsecond=0)
    events = prepare_events(rows, history)
    relevant = scoped_rows(rows, **scope)
    if len(relevant) < 50:
        raise ValueError('Se requieren al menos 50 reportes para el experimento; esto no garantiza validez operativa.')
    first = min(parse_time(r['occurred_at']).date() for r in relevant)
    first = max(first, end.date()-timedelta(days=730))
    start = first+timedelta(days=28)
    # Dos días de maduración de etiquetas antes de la evaluación final.
    evaluation_end = end.date()-timedelta(days=2)
    if (evaluation_end-start).days < 37:
        raise ValueError('Falta historia: se necesitan 28 días de rezagos, 14 de entrenamiento, 21 de evaluación y 2 de maduración.')
    cov = coverage_summary(coverage, first, end.date()-timedelta(days=1))
    if cov['status'] != 'complete':
        raise ValueError('Declara y verifica la cobertura del intervalo completo antes de tratar días sin registros como ceros.')
    from analytics import BOUNDS
    from insights import STEP
    zones = {cell_info((col,row))['name']:(col,row) for col in range(math.ceil((BOUNDS['east']-BOUNDS['west'])/STEP)) for row in range(math.ceil((BOUNDS['north']-BOUNDS['south'])/STEP))}
    truth = counts_asof(events, end, scope)
    cached = {}
    def at(day):
        if day not in cached:
            cached[day] = counts_asof(events, datetime.combine(day, datetime.min.time(), tzinfo=clock.tzinfo), scope)
        return cached[day]
    matrices={}
    feature_days={}
    def training(cutoff, excluded=None, variant="poisson"):
        excluded=set(excluded or [])
        cache_key=(cutoff,tuple(sorted(excluded)))
        if cache_key not in matrices:
            labels = at(cutoff)
            xs, ys = [], []
            day = start
            while day < cutoff-timedelta(days=2):
                known = at(day)
                if day not in feature_days:
                    feature_days[day]={z:features(known,z,day,zones) for z in zones}
                for z in zones:
                    if z not in excluded:
                        xs.append(feature_days[day][z]); ys.append(labels[z, day])
                day += timedelta(days=1)
            matrices[cache_key]=(xs,ys)
        xs,ys=matrices[cache_key]
        if variant=='no_neighbours':xs=[row[:5]+[0.0]+row[6:] for row in xs]
        if variant=='no_calendar':xs=[row[:6]+[0.0,0.0] for row in xs]
        alpha=fit_poisson(xs,ys)['dispersion'] if variant=='nb' else 0
        return fit_poisson(xs,ys,nb_alpha=max(.0001,alpha)) if variant=='nb' else fit_poisson(xs,ys), len(xs)
    folds, all_actual, all_model, all_base, covered = [], [], [], [], []
    widths=[];probabilities=[];baseline_probabilities=[]
    comparisons={k:[] for k in ("nb","no_neighbours","no_calendar")}
    for fold in range(3):
        progress('Evaluación temporal '+str(fold+1)+' de 3: Poisson, NB2 y aporte de variables')
        cutoff = evaluation_end-timedelta(days=21-7*fold)
        model, n = training(cutoff)
        # Pronóstico de 7 días desde un único origen; no incorpora observaciones futuras.
        working = at(cutoff).copy()
        base_counts = working.copy()
        actual, predicted, reference = [], [], []
        for offset in range(8):
            day = cutoff+timedelta(days=offset)
            for z in zones:
                mu = predict(model['coefficients'], features(working, z, day, zones))
                baseline = seasonal(base_counts, z, day)
                target = truth[z, day]
                lo, hi = interval(mu, model['dispersion'])
                if offset:
                    actual.append(target); predicted.append(mu); reference.append(baseline)
                    covered.append(lo <= target <= hi);widths.append(hi-lo)
                    probabilities.append(probability_any(mu,model['dispersion']));baseline_probabilities.append(probability_any(baseline))
                working[z, day] = mu; base_counts[z, day] = baseline
        folds.append({'train_end': (cutoff-timedelta(days=3)).isoformat(), 'issued_at': cutoff.isoformat(),
                      'test_start': (cutoff+timedelta(days=1)).isoformat(), 'test_end': (cutoff+timedelta(days=7)).isoformat(),
                      'training_samples': n, 'model': metrics(actual, predicted), 'baseline': metrics(actual, reference),
                      'converged': model['converged']})
        for variant in comparisons:
            candidate,_=training(cutoff,variant=variant)
            candidate_counts=at(cutoff).copy();values=[]
            for offset in range(8):
                day=cutoff+timedelta(days=offset)
                for z in zones:
                    row=features(candidate_counts,z,day,zones)
                    if variant=='no_neighbours':row[5]=0
                    if variant=='no_calendar':row[6:]=[0,0]
                    mu=predict(candidate['coefficients'],row)
                    if offset:values.append(mu)
                    candidate_counts[z,day]=mu
            comparisons[variant].extend(values)
        all_actual += actual; all_model += predicted; all_base += reference
    final, samples = training(end.date())
    progress('Comprobando generalización geográfica e intervalos')
    scores, baseline = metrics(all_actual, all_model), metrics(all_actual, all_base)
    geographic = None
    geo_cutoff=evaluation_end-timedelta(days=7)
    geo_known=at(geo_cutoff)
    active_geo=[z for z in zones if sum(n for (name,day),n in geo_known.items() if name==z and start<=day<geo_cutoff-timedelta(days=2))>0]
    if len(active_geo) >= 3:
        cutoff = evaluation_end-timedelta(days=7)
        known=at(cutoff)
        active=active_geo
        held_out=max(active,key=lambda z:sum(n for (name,_),n in known.items() if name==z))
        held_zones=sorted(active,key=lambda z:(abs(zones[z][0]-zones[held_out][0])+abs(zones[z][1]-zones[held_out][1]),z))[:3]
        excluded={z for z in zones if any(max(abs(zones[z][0]-zones[h][0]),abs(zones[z][1]-zones[h][1]))<=1 for h in held_zones)}
        buffer_used=any(z not in excluded for z in active)
        if not buffer_used:excluded=set(held_zones[:1]);held_zones=held_zones[:1]
        candidate, _ = training(cutoff, excluded)
        working = at(cutoff).copy()
        actual, estimated = [], []
        for offset in range(8):
            day = cutoff+timedelta(days=offset)
            mus = {z: predict(candidate['coefficients'], features(working, z, day, zones)) for z in zones}
            if offset:
                for held in held_zones:
                    actual.append(truth[held, day]); estimated.append(mus[held])
            for z, mu in mus.items():
                working[z, day] = mu
        geographic = {'zone': ', '.join(held_zones),'zones':held_zones,'buffer_used':buffer_used, 'metrics': metrics(actual, estimated),
                      'meaning': 'Celdas excluidas de las etiquetas de ajuste, con franja vecina de separación cuando hay muestra restante. Conserva historia local disponible; no mide arranque sin historia.'}
    synthetic = any(r.get('synthetic', 1) for r in relevant)
    interval_coverage = round(mean(covered)*100, 1)
    calibration_n=len(all_actual)*2//3
    residuals=sorted(abs(y-p) for y,p in zip(all_actual[:calibration_n],all_base[:calibration_n]))
    quantile=residuals[min(len(residuals)-1,math.ceil((len(residuals)+1)*.8)-1)]
    base_intervals=[(max(0,math.floor(p-quantile)),math.ceil(p+quantile),y) for p,y in zip(all_base[calibration_n:],all_actual[calibration_n:])]
    baseline_interval={'absolute_residual_quantile':quantile,'calibration_n':calibration_n,'test_n':len(base_intervals),
        'test_coverage_percent':round(mean(lo<=y<=hi for lo,hi,y in base_intervals)*100,1),
        'mean_width':round(mean(hi-lo for lo,hi,_ in base_intervals),3),
        'method':'Error absoluto de las dos primeras particiones; cobertura medida en la tercera. Aproximación temporal, sin garantía de intercambio.'}
    binary=[int(y>0) for y in all_actual]
    brier=mean((p-y)**2 for p,y in zip(probabilities,binary))
    base_brier=mean((p-y)**2 for p,y in zip(baseline_probabilities,binary))
    calibration=[]
    for bucket in range(10):
        selected=[(p,y) for p,y in zip(probabilities,binary) if min(9,int(p*10))==bucket]
        if selected:calibration.append({'range':[bucket/10,(bucket+1)/10],'n':len(selected),'predicted':round(mean(p for p,_ in selected),4),'observed':round(mean(y for _,y in selected),4)})
    improvement = (baseline['mae']-scores['mae'])/baseline['mae'] if baseline['mae'] else 0
    gates = {'real_data': not synthetic, 'field_coverage': cov['sources'] == ['field'],
             'minimum_history': (end.date()-first).days >= 90,
             'minimum_events': sum(n for (_, day), n in truth.items() if first <= day < end.date()) >= 200,
             'beats_baseline': improvement >= .05,
             'stable_folds': sum(f['model']['mae'] < f['baseline']['mae'] for f in folds) >= 2,
             'interval_coverage': 65 <= interval_coverage <= 95, 'converged': final['converged'],
             'probability_skill':brier<base_brier,
             'review_history': all(r['_states'] for r in events if r['id'] in {x['id'] for x in relevant})}
    result = {'algorithm': 'Poisson regularizado', 'version': VERSION, 'status': 'experimental' if synthetic else 'candidate',
            'synthetic': synthetic, 'scope': scope, 'features': FEATURES, 'artifact': final,
            'trained_at': clock.isoformat(), 'training_start': start.isoformat(), 'training_end': (end.date()-timedelta(days=3)).isoformat(),
            'data_hash': fingerprint(rows), 'training_samples': samples, 'coverage': cov, 'zones': zones,
            'history_hash': metadata_hash(history), 'coverage_hash': metadata_hash(coverage),
            'evaluation': {'model': scores, 'baseline': baseline, 'baseline_name': 'Media de los cuatro mismos días de semana anteriores',
                           'folds': folds, 'interval_coverage_percent': interval_coverage, 'interval_level': 80,
                           'mean_interval_width':round(mean(widths),3),
                           'baseline_interval':baseline_interval,
                           'probability':{'brier':round(brier,5),'baseline_brier':round(base_brier,5),'positive_windows':sum(binary),'calibration':calibration,'meaning':'Probabilidad de al menos un reporte revisado por celda y día; evaluación temporal.'},
                           'comparisons':{k:metrics(all_actual,v) for k,v in comparisons.items()},
                           'improvement_percent': round(improvement*100, 2), 'geographic': geographic},
            'gates': gates, 'eligible': all(gates.values()),
            'limitations': ['Estimación de reportes revisados, no de delitos reales ni riesgo individual.',
                            'Intervalos de conteo aproximados: dispersión estimada, sin incertidumbre de parámetros.',
                            'Los umbrales de aprobación son criterios iniciales del proyecto, pendientes de validación externa.',
                            'Los datos sintéticos nunca habilitan uso operativo.']}

    from window_forecasting import train as train_windows
    progress('Evaluando 3, 6, 12 y 24 horas en 28 orígenes históricos')
    result['window_model']=train_windows(events,scope,zones,datetime.combine(first,datetime.min.time(),tzinfo=clock.tzinfo),end)
    return result


def forecast(model, rows, history, clock=None):
    clock = clock or now()
    day = clock.date()
    origin = clock.replace(hour=0, minute=0, second=0, microsecond=0)
    counts = counts_asof(prepare_events(rows, history), clock, model['scope'])
    zones = {k: tuple(v) for k, v in model['zones'].items()}
    by_zone = {z: [] for z in zones}
    artifact = model['artifact']
    base_counts = counts.copy()
    use_reference=model['evaluation']['model']['mae']>=model['evaluation']['baseline']['mae'] or not artifact['converged']
    for offset in range(8):
        target = day+timedelta(days=offset)
        mus = {z: predict(artifact['coefficients'], features(counts, z, target, zones)) for z in zones}
        for z, mu in mus.items():
            low, high = interval(mu, artifact['dispersion'])
            baseline = seasonal(base_counts, z, target)
            if use_reference and model['evaluation'].get('baseline_interval'):
                q=model['evaluation']['baseline_interval']['absolute_residual_quantile']
                low,high=max(0,math.floor(baseline-q)),math.ceil(baseline+q)
            if offset:
                by_zone[z].append({'date': target.isoformat(), 'expected': round(baseline if use_reference else mu, 3),
                                   'candidate_expected':round(mu,3),'lower':low if not use_reference or model['evaluation'].get('baseline_interval') else None,'upper':high if not use_reference or model['evaluation'].get('baseline_interval') else None,
                                   'baseline': round(baseline, 3),'probability_any':None if use_reference else round(probability_any(mu,artifact['dispersion']),5)})
            counts[z, target] = mu
            base_counts[z, target] = baseline
    from window_forecasting import project
    windows={z:project(model['window_model'],clock,z,model['status']!='approved') for z in zones} if model.get('window_model') else {}
    return {'windows':windows,'selected_method':'Referencia estacional' if use_reference else 'Poisson regularizado',
            'selection_reason':'El candidato no mejoró MAE o no convergió; se utiliza la referencia. Sus intervalos y probabilidades no se heredan del candidato.' if use_reference else 'El candidato mejoró MAE en evaluación temporal; revisar los demás criterios.',
            'issued_at': clock.isoformat(), 'input_cutoff': clock.isoformat(), 'event_cutoff': origin.isoformat(), 'model_id': model.get('id'),
            'model_version': model['version'], 'data_hash': fingerprint(rows), 'scope': model['scope'],
            'history_hash': metadata_hash(history),
            'experimental': model['status'] != 'approved', 'interval_level': 80, 'zones': by_zone,
            'meaning': 'Conteos futuros de reportes revisados; horizonte de siete días.',
            'limitations': model['limitations']}
