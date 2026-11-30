"""Decisiones estructuradas. No requiere IA generativa ni ejecuta intervenciones."""
import hashlib
import json
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from analytics import now, parse_time, VALID_STATUSES, TYPES, harm, critical_reasons, duplicate_candidates, spatial_index, spatial_candidates
from insights import cell_info, cell_key
from intelligence import scoped_rows

POLICY=json.loads((Path(__file__).parent/'decision_policy.json').read_text(encoding='utf-8'))
DAYS=['lunes','martes','miércoles','jueves','viernes','sábado','domingo']
CATALOG={
 'persona':('Robos o hurtos contra personas','Evaluar presencia preventiva y revisar los puntos de concentración de hechos contra personas','Serenazgo y coordinación PNP','Personal de prevención; disponibilidad por confirmar'),
 'negocio':('Hechos contra negocios','Coordinar con comerciantes la revisión de accesos y procedimientos de apertura y cierre','Comerciantes y Serenazgo','Equipo de inspección y enlace con comerciantes; por confirmar'),
 'vivienda':('Hechos contra viviendas','Verificar accesos y acordar medidas de cuidado con responsables y coordinación vecinal','Propietarios y coordinación vecinal','Equipo de inspección y enlace vecinal; por confirmar'),
 'vehiculo':('Sustracción de vehículos o autopartes','Inspeccionar los puntos de estacionamiento y evaluar medidas de custodia de vehículos y autopartes','Serenazgo y coordinación PNP','Equipo de inspección y enlace; por confirmar')}

def minute_text(value):
    return f'{value%1440//60:02d}:{value%60:02d}'

def in_window(t, weekdays, start, end):
    minute=t.hour*60+t.minute
    if start<end: return t.weekday() in weekdays and start<=minute<end
    return (t.weekday() in weekdays and minute>=start) or ((t.weekday()-1)%7 in weekdays and minute<end)

def temporal_windows(items, policy=POLICY):
    """Ventanas conjuntas de 30 minutos; las que cruzan medianoche conservan su día inicial."""
    if len(items)<policy['minimum_reports']: return []
    times=[parse_time(r['occurred_at']) for r in items]
    slots=Counter(t.weekday()*48+t.hour*2+t.minute//30 for t in times)
    prefix=[0]
    for i in range(672):prefix.append(prefix[-1]+slots[i%336])
    totals=Counter(t.weekday() for t in times)
    candidates=[]
    for day in range(7):
        if totals[day]<4:continue
        best=None
        for width in range(2,policy['maximum_window_hours']*2+1):
            options=[]
            for start in range(48):
                at=day*48+start;n=prefix[at+width]-prefix[at]
                if n>=max(4,totals[day]*policy['window_fraction']):options.append((n,start))
            for n,start in sorted(options,reverse=True):
                a=start*30;b=(start+width)*30%1440
                matched=[t for t in times if in_window(t,[day],a,b)]
                weeks=len({(t.isocalendar().year,t.isocalendar().week) for t in matched})
                if weeks>=policy['minimum_distinct_weeks']:
                    best={'weekday':day,'day':DAYS[day],'start_minute':a,'end_minute':b,'count':n,'distinct_weeks':weeks,
                          'start':minute_text(a),'end':minute_text(b),'next_day':b<=a,
                          'intervention_start':minute_text(a-policy['preparation_minutes']),
                          'preparation_previous_day':a<policy['preparation_minutes'],
                          'intervention_end':minute_text(b+policy['preparation_minutes']),
                          'preparation_minutes':policy['preparation_minutes']}
                    break
            if best:break
        if best:candidates.append(best)
    chosen=[];occupied=set()
    for w in sorted(candidates,key=lambda w:(-w['count'],-w['distinct_weeks'],w['weekday'])):
        length=(w['end_minute']-w['start_minute'])%1440//30
        points={(w['weekday']*48+w['start_minute']//30+i)%336 for i in range(length)}
        if not points&occupied:chosen.append(w);occupied|=points
        if len(chosen)==2:break
    return chosen

def prevention(rows, analysis, scope, forecast=None, forecast_zones=None, clock=None):
    clock=clock or now();cutoff=clock.replace(hour=0,minute=0,second=0,microsecond=0)
    start=parse_time(analysis['period']['start'])
    groups=defaultdict(list)
    for r in scoped_rows(rows,**scope):
        if r['status'] in VALID_STATUSES and start<=parse_time(r['occurred_at'])<cutoff:
            groups[cell_info(cell_key(r))['name']].append(r)
    result=[]
    for p in analysis['profiles']:
        items=groups[p['name']];kinds=Counter(r['subtype'] for r in items)
        kind=kinds.most_common(1)[0][0] if kinds else None
        problem,action,area,resources=CATALOG.get(kind,('Información insuficiente','Completar y verificar los registros','Equipo de revisión','Sin determinar'))
        # El horario corresponde a la modalidad objeto de la intervención.
        target=[r for r in items if r['subtype']==kind]
        windows=temporal_windows(target)
        severe=sum(bool(r.get('weapon') or r.get('injury')) for r in target)
        if len(target)<POLICY['minimum_reports'] or p['coverage']['status']!='complete':
            priority='indeterminada';reasons=['Muestra o cobertura insuficiente para priorización preventiva.']
        elif severe>=POLICY['high_severe_reports'] and p['trend']=='creciente':
            priority='critica';reasons=[f'{severe} reportes con arma o lesión y tendencia creciente de la celda.']
        elif severe>=POLICY['high_severe_reports'] or p['trend']=='creciente':
            priority='alta';reasons=[f'{severe} reportes con arma o lesión; tendencia {p["trend"]}.']
        elif p['recurrent_weeks']>=2:
            priority='media';reasons=[f'Recurrencia en {p["recurrent_weeks"]} de cuatro semanas.']
        else:
            priority='baja';reasons=['No se cumplieron criterios de mayor prioridad; no significa ausencia de riesgo.']
        prediction=None
        f=(forecast_zones or {}).get(p['name'])
        if f and forecast:
            expected=sum(x['expected'] for x in f);base=sum(x['baseline'] for x in f)
            prediction={'id':forecast.get('prediction_id'),'expected':round(expected,2),'baseline':round(base,2),
                'start':f[0]['date'],'end':f[-1]['date'],'experimental':forecast['experimental']}
            if not prediction['experimental'] and priority not in {'indeterminada','critica'} and expected>=base*POLICY['forecast_increase_ratio'] and expected-base>=3:
                priority='alta';reasons.append('Proyección aprobada supera la referencia para esta modalidad y celda.')
        synthetic=any(r.get('synthetic',1) for r in items)
        if not windows: action='Inspeccionar y completar la información sobre '+problem.lower()+' antes de fijar un horario de intervención'
        key=hashlib.sha256(json.dumps([p['name'],scope,kind,analysis['period'],clock.date().isocalendar()[:2],POLICY['version']],sort_keys=True).encode()).hexdigest()
        result.append({'key':key,'zone':p['name'],'priority':priority,'problem':problem,'subtype':kind,
            'action':action,'suggested_area':area,'resources':resources,'resource_availability':'unknown',
            'windows':windows,'reasons':reasons,'evidence':{'reports':len(target),'total_cell_reports':len(items),
            'severe':severe,'weeks':p['recurrent_weeks'],'trend':p['trend'],'period':analysis['period'],
            'coverage':p['coverage'],'modality':kind},'prediction':prediction,'policy_version':POLICY['version'],
            'policy_status':POLICY['status'],'synthetic':synthetic,'confidence':'Patrón horario repetido' if windows else 'Horario sin evidencia suficiente',
            'target_outcome':'Reducir oportunidades de sustracción y documentar condiciones que requieren atención; sin efecto porcentual demostrado.',
            'if_unattended':'El patrón podría continuar, pero estos antecedentes no permiten afirmar que ocurrirá un nuevo hecho.',
            'follow_up':'Comparar conteos revisados en los mismos días y ventanas antes y después de la ejecución, y con el resto del área; revisar cambios de captación.',
            'limitations':['Prioridad por reglas iniciales, no probabilidad de delito.',
              'El margen de preparación es una política configurable; no una hora aprendida por el modelo.',
              'La inspección no presupone deficiencias de infraestructura.']})
    order={'critica':0,'alta':1,'media':2,'baja':3,'indeterminada':4}
    return sorted(result,key=lambda r:(order[r['priority']],-r['evidence']['severe'],-r['evidence']['reports']))

def response_plan(rows, zone='all', clock=None):
    clock=clock or now();index=spatial_index(rows);closed=defaultdict(list);eligible=[]
    for r in rows:
        name=cell_info(cell_key(r))['name']
        if r.get('attention_status')=='closed':closed[name,r['subtype']].append(r)
        if zone!='all' and zone!=name:continue
        if r['status'] not in {'recibido',*VALID_STATUSES}:continue
        age=(clock-parse_time(r['created_at'])).total_seconds()/3600
        if r.get('attention_status')=='closed' or not (age<=24*30 or r.get('attention_status') in {'pending','attending'}):continue
        eligible.append(r)
    eligible.sort(key=lambda r:(-int(bool(r.get('injury') or r.get('weapon')))*(2 if 0<=(clock-parse_time(r['occurred_at'])).total_seconds()<=21600 else 1),r['created_at']))
    result=[]
    for r in eligible[:200]:
        name=cell_info(cell_key(r))['name'];occurred=parse_time(r['occurred_at'])
        current=0<=(clock-occurred).total_seconds()<=6*3600
        severe=bool(r.get('injury') or r.get('weapon'))
        priority='critica' if severe and current else 'alta' if severe else 'media' if r.get('due_at') and parse_time(r['due_at'])<clock else 'baja'
        duplicates=duplicate_candidates(r,spatial_candidates(index,r))
        past=[x['id'] for x in closed[name,r['subtype']] if 0<(occurred-parse_time(x['occurred_at'])).total_seconds()<=90*86400][:3]
        result.append({'report_id':r['id'],'zone':name,'subtype':r['subtype'],'occurred_at':r['occurred_at'],
            'created_at':r['created_at'],'verification':r['status'],'attention_status':r.get('attention_status','unknown'),
            'priority':priority,'reasons':critical_reasons(r),'possible_duplicates':duplicates[:8],
            'possible_recurrence':past,'recurrence_meaning':'Antecedentes de atención cerrada; puede tratarse de un nuevo hecho distinto.',
            'age_hours':round((clock-parse_time(r['created_at'])).total_seconds()/3600,1),
            'overdue':bool(r.get('due_at') and parse_time(r['due_at'])<clock),'due_at':r.get('due_at'),
            'action':('Verificar peligro actual y acudir a canales oficiales de emergencia si corresponde. ' if severe and current else '')+
                'Comprobar evidencia y posibles duplicados, asignar responsable y documentar la atención.',
            'response_time':'Evaluación inmediata' if priority=='critica' else 'Revisión prioritaria' if priority=='alta' else 'Según plazo acordado con el responsable',
            'arrival_estimate':None,'suggested_area':'Serenazgo / coordinación PNP' if severe else 'Equipo de revisión',
            'synthetic':bool(r.get('synthetic',1))})
    return result

def build(rows,analysis,scope,forecast=None,forecast_zones=None,zone='all',clock=None):
    return {'preventive':prevention(rows,analysis,scope,forecast,forecast_zones,clock),
            'reactive':response_plan(rows,zone,clock),'policy':POLICY,
            'attention_counts':dict(Counter(r.get('attention_status','unknown') for r in scoped_rows(rows,**scope,zone=zone)
                                          if r['status'] not in {'descartado','duplicado'}))}
