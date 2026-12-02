"""Análisis preventivo y reactivo explicable. No depende de un proveedor de texto."""
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import mean, median, pstdev

from analytics import VALID_STATUSES, now, parse_time, selected, harm, critical_reasons, duplicate_candidates, BOUNDS
from insights import cell_info, cell_key
from legal import family as legal_family

VERSION = 'intelligence-3.0'
BANDS = ['00:00–05:59', '06:00–11:59', '12:00–17:59', '18:00–23:59']
WEEKDAYS = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']


def fingerprint(rows):
    fields = ('id', 'occurred_at', 'created_at', 'lat', 'lng', 'status', 'subtype', 'force', 'weapon',
              'injury', 'value_band', 'legal_class', 'synthetic', 'location_accuracy', 'location_source')
    values = [{k: r.get(k) for k in fields} for r in sorted(rows, key=lambda r: r['id'])]
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def scoped_rows(rows, subtype='all', band='all', family='all', zone='all'):
    result = []
    for r in rows:
        if subtype != 'all' and r['subtype'] != subtype:
            continue
        if band != 'all' and parse_time(r['occurred_at']).hour // 6 != int(band):
            continue
        if family != 'all' and legal_family(r) != family:
            continue
        if zone != 'all' and zone != cell_info(cell_key(r))['name']:
            continue
        result.append(r)
    return result


def coverage_summary(coverage, start, end, zone='all', *, allow_demo=True):
    """La ausencia de registros no define cobertura; solo cuentan intervalos declarados."""
    known = set()
    sources = set()
    for interval in coverage:
        if interval['zone'] not in {'all', zone} or (not allow_demo and interval['source'] != 'field'):
            continue
        a = max(start, datetime.fromisoformat(interval['start_date']).date())
        b = min(end, datetime.fromisoformat(interval['end_date']).date())
        while a <= b:
            known.add(a)
            a += timedelta(days=1)
        sources.add(interval['source'])
    total = max(0, (end-start).days+1)
    observed = len(known)
    return {'status': 'complete' if total and observed == total else 'partial' if observed else 'unknown',
            'observed_days': observed, 'requested_days': total,
            'percent': round(100*observed/total, 1) if total else None,
            'sources': sorted(sources), 'start': start.isoformat(), 'end': end.isoformat(),
            'message': f'{observed} de {total} días con cobertura declarada. '
                       + ('Cobertura sintética para demostración.' if sources == {'demo'} else 'La declaración de cobertura requiere verificación humana.')}


def pearson(a, b):
    ma, mb = mean(a), mean(b)
    numerator = sum((x-ma)*(y-mb) for x, y in zip(a, b))
    denominator = math.sqrt(sum((x-ma)**2 for x in a)*sum((y-mb)**2 for y in b))
    return round(numerator/denominator, 3) if denominator else None


def analyze_zones(rows, days=30, subtype='all', band='all', family='all', zone='all', clock=None, coverage=()):
    clock = clock or now()
    # Todas las comparaciones preventivas excluyen el día en curso.
    end = clock.replace(hour=0, minute=0, second=0, microsecond=0)
    filtered = scoped_rows(rows, subtype, band, family)
    reviewed = [r for r in filtered if r['status'] in VALID_STATUSES and parse_time(r['occurred_at']) < end]
    by_zone = defaultdict(list)
    for r in reviewed:
        by_zone[cell_info(cell_key(r))['name']].append(r)
    comparisons, profiles, signals = [], [], []
    for name, items in sorted(by_zone.items()):
        current = [r for r in items if end-timedelta(days=days) <= parse_time(r['occurred_at']) < end]
        previous = [r for r in items if end-timedelta(days=2*days) <= parse_time(r['occurred_at']) < end-timedelta(days=days)]
        weekly = [sum(end-timedelta(days=7*(i+1)) <= parse_time(r['occurred_at']) < end-timedelta(days=7*i) for r in items)
                  for i in range(8)][::-1]
        recent, reference = weekly[-1], weekly[-5:-1]
        average = mean(reference)
        deviation = pstdev(reference)
        # Umbral exploratorio: media + 2 desviaciones, piso de incremento de 3.
        upper = max(average+2*deviation, average+3)
        history_cov = coverage_summary(coverage, (end-timedelta(days=35)).date(), (end-timedelta(days=1)).date(), name)
        enough = history_cov['status'] == 'complete' and sum(reference) >= 5
        anomaly = enough and recent > upper
        recurrent = sum(v >= 3 for v in weekly[-4:])
        hours = Counter(parse_time(r['occurred_at']).hour//6 for r in current)
        weekdays = Counter(parse_time(r['occurred_at']).weekday() for r in current)
        impact = sum(harm(r)['score'] for r in current)
        if current:
            info = cell_info(cell_key(current[0]))
        else:
            info = cell_info(cell_key(items[0]))
        trend = 'insuficiente'
        if history_cov['status'] == 'complete' and sum(weekly[-4:]) >= 12:
            earlier, later = sum(weekly[-4:-2]), sum(weekly[-2:])
            trend = 'creciente' if later >= earlier+3 and later >= earlier*1.25 else 'decreciente' if earlier >= later+3 and later <= earlier*.75 else 'estable'
        rec = {'name': name, 'count': len(current), 'previous': len(previous), 'harm': impact,
               'change': len(current)-len(previous), 'weeks': weekly, 'recurrent_weeks': recurrent,
               'recent': recent, 'baseline': round(average, 2), 'upper': round(upper, 2),
               'anomaly': anomaly, 'history_sufficient': enough, 'trend': trend,
               'peak_band': hours.most_common(1)[0][0] if hours else None,
               'peak_band_count': hours.most_common(1)[0][1] if hours else 0,
               'peak_day': weekdays.most_common(1)[0][0] if weekdays else None,
               'coverage': history_cov, 'lat': info['lat'], 'lng': info['lng'], 'step': info['step'],
               'attention_pending':sum(r.get('attention_status') in {'pending','attending'} for r in current),
               'recent_harm': sum(harm(r)['score'] for r in current if parse_time(r['occurred_at']) >= end-timedelta(days=7))}
        profiles.append(rec)
        if len(current) >= 3:
            comparisons.append({**rec, 'previous': len(previous) if len(previous) >= 3 else None,
                                'change': len(current)-len(previous) if len(previous) >= 3 else None})
        if zone not in {'all', name}:
            continue
        if recurrent >= 2:
            signals.append({'key': f'preventive:{name}:{(end.date()-timedelta(days=end.weekday())).isoformat()}',
                            'zone': name, 'kind': 'preventive', 'severity': 'media', 'title': 'Recurrencia en semanas completas',
                            'evidence': {'weeks': weekly[-4:], 'recurrent_weeks': recurrent, 'cutoff': end.isoformat()},
                            'recommendation': 'Revisar las franjas recurrentes y acordar una acción preventiva con responsable e indicador.'})
        if anomaly:
            signals.append({'key': f'anomaly:{name}', 'zone': name, 'kind': 'anomaly', 'severity': 'alta',
                            'title': 'Cambio respecto de la referencia histórica',
                            'evidence': {'recent_7d': recent, 'reference_7d_mean': round(average, 2), 'upper': round(upper, 2),
                                         'reference_weeks': reference, 'cutoff': end.isoformat()},
                            'recommendation': 'Comprobar duplicados, cambios de captación y contexto antes de reforzar una intervención.'})
    # Perfiles relativos: normalización explícita contra el máximo del mismo conjunto.
    maxima = [max((p[k] for p in profiles), default=0) for k in ('count', 'harm', 'recurrent_weeks', 'recent_harm','attention_pending')]
    for p in profiles:
        raw = [p[k] for k in ('count', 'harm', 'recurrent_weeks', 'recent_harm','attention_pending')]
        p['radar'] = {'labels': ['Reportes', 'Daño', 'Recurrencia', 'Daño reciente','Atención pendiente'], 'raw': raw,
                      'values': [round(100*v/m, 1) if m else 0 for v, m in zip(raw, maxima)], 'maxima': maxima,
                      'meaning': 'Porcentaje del máximo de las zonas del filtro. No es probabilidad ni riesgo calibrado.'}
        for comparison in comparisons:
            if comparison['name'] == p['name']:
                comparison['radar'] = p['radar']
    profiles.sort(key=lambda p: (-p['harm'], -p['count'], p['name']))
    comparisons.sort(key=lambda p: (-p['harm'], p['name']))
    chosen = [p for p in profiles if zone == 'all' or p['name'] == zone]
    neighbours = []
    if zone != 'all' and chosen:
        origin = chosen[0]
        for other in profiles:
            if other['name'] == zone or other['count'] < 3:
                continue
            if abs(origin['lat']-other['lat']) <= origin['step']*1.01 and abs(origin['lng']-other['lng']) <= origin['step']*1.01:
                first_week = (end-timedelta(days=56)).date()
                last_day = (end-timedelta(days=1)).date()
                comparable = coverage_summary(coverage, first_week, last_day, origin['name'])['status'] == 'complete' and coverage_summary(coverage, first_week, last_day, other['name'])['status'] == 'complete'
                correlation = pearson(origin['weeks'], other['weeks']) if comparable and sum(origin['weeks']) >= 12 and sum(other['weeks']) >= 12 else None
                neighbours.append({'zone': other['name'], 'count': other['count'], 'weeks': 8, 'correlation': correlation,
                                   'message': 'Asociación exploratoria, sin causalidad ni evidencia de desplazamiento.' if correlation is not None else 'Datos insuficientes para comparar el patrón temporal.'})
    return {'profiles': chosen, 'comparisons': comparisons, 'signals': signals, 'neighbours': neighbours,
            'period': {'start': (end-timedelta(days=days)).date().isoformat(), 'end': (end-timedelta(days=1)).date().isoformat()},
            'cutoff': end.isoformat(), 'method': 'Reglas preventivas y referencia de cuatro semanas completas; umbrales exploratorios.',
            'version': VERSION}


def reactive_signals(rows, clock=None):
    clock = clock or now()
    signals = []
    for r in rows:
        created = parse_time(r['created_at'])
        if r['status'] not in {'recibido', *VALID_STATUSES} or not clock-timedelta(hours=24) <= created <= clock:
            continue
        reasons = critical_reasons(r)
        if not reasons:
            continue
        name = cell_info(cell_key(r))['name']
        signals.append({'key': 'report:'+r['id'], 'zone': name, 'kind': 'reactive',
                        'severity': 'alta' if r.get('injury') or r.get('weapon') else 'media',
                        'title': 'Nuevo reporte que requiere revisión',
                        'evidence': {'report_id': r['id'], 'status': r['status'], 'created_at': r['created_at'],
                                     'occurred_at': r['occurred_at'], 'harm': harm(r)['score'], 'reasons': reasons,
                                     'provisional': r['status'] == 'recibido'},
                        'recommendation': 'Verificar el reporte y su evidencia. Una alerta del prototipo no constituye despacho ni denuncia oficial.'})
    return signals


def daily_changes(rows, history, coverage, clock=None):
    """Comparación de ventanas móviles de 24 h con información conocida al cierre de cada ventana."""
    clock=clock or now();states=defaultdict(list)
    for h in history:states[h['report_id']].append(h)
    for hs in states.values():hs.sort(key=lambda h:h['timestamp'])
    values=defaultdict(lambda:[0]*5)
    for r in rows:
        occurred,created=parse_time(r['occurred_at']),parse_time(r['created_at'])
        for i in range(5):
            end=clock-timedelta(days=7*i)
            if not end-timedelta(hours=24)<=occurred<end or created>=end:continue
            known=[h for h in states[r['id']] if parse_time(h['timestamp'])<end]
            state=known[-1]['status'] if known else r['status'] if r.get('synthetic') and not states[r['id']] else None
            if state in VALID_STATUSES:values[cell_info(cell_key(r))['name']][i]+=1
    results=[]
    for zone,counts in sorted(values.items()):
        cov=coverage_summary(coverage,(clock-timedelta(days=29)).date(),clock.date(),zone)
        ref=counts[1:];baseline=mean(ref);threshold=max(baseline+3,baseline+2*pstdev(ref))
        enough=cov['status']=='complete' and sum(ref)>=8
        results.append({'zone':zone,'recent_24h':counts[0],'reference_24h_mean':round(baseline,2),
            'reference_windows':ref,'upper':round(threshold,2),'sufficient':enough,'anomaly':enough and counts[0]>threshold,
            'start':(clock-timedelta(hours=24)).isoformat(),'end':clock.isoformat(),
            'meaning':'Reportes revisados conocidos al cierre de cada ventana comparable; no incluye reportes pendientes como hechos confirmados.'})
    return results


def quality_report(rows, clock=None):
    clock = clock or now()
    required = ('occurred_at', 'created_at', 'lat', 'lng', 'subtype', 'description', 'force', 'value_band')
    missing = [{'field': k, 'count': sum(r.get(k) in (None, '', 'sin_dato') for r in rows)} for k in required]
    candidates = set()
    # Prefiltrar por día reduce el coste de buscar coincidencias en historias grandes.
    groups = defaultdict(list)
    for r in rows:
        groups[parse_time(r['occurred_at']).date()].append(r)
    for day, items in groups.items():
        nearby = groups.get(day-timedelta(days=1), [])+items+groups.get(day+timedelta(days=1), [])
        for r in items:
            for rid in duplicate_candidates(r, nearby):
                candidates.add(tuple(sorted((r['id'], rid))))
    monthly = Counter(parse_time(r['occurred_at']).strftime('%Y-%m') for r in rows)
    statuses = Counter(r['status'] for r in rows)
    delays = [(parse_time(r['created_at'])-parse_time(r['occurred_at'])).total_seconds()/3600 for r in rows]
    return {'total': len(rows), 'missing': missing, 'duplicate_pairs': len(candidates),
            'confirmed_duplicates': statuses['duplicado'], 'statuses': dict(statuses),
            'synthetic': sum(bool(r.get('synthetic', 1)) for r in rows),
            'gps_with_accuracy': sum(r.get('location_accuracy') is not None for r in rows),
            'outside_area': sum(not (BOUNDS['south'] <= r['lat'] <= BOUNDS['north'] and BOUNDS['west'] <= r['lng'] <= BOUNDS['east']) for r in rows),
            'future_or_negative_delay': sum(d < 0 for d in delays),
            'median_reporting_delay_hours': round(median([d for d in delays if d >= 0]), 2) if any(d >= 0 for d in delays) else None,
            'monthly': [{'month': k, 'count': v} for k, v in sorted(monthly.items())],
            'limitations': ['Completitud y consistencia no certifican veracidad.',
                            'El subregistro y la participación desigual impiden estimar tasas poblacionales.',
                            'Los casos graves no se eliminan como valores atípicos.']}


def public_analysis(result, allowed):
    """No exponer los conteos espaciales reservados del motor operativo."""
    fields = ('name', 'count', 'harm', 'trend', 'radar', 'recurrent_weeks', 'coverage',
              'peak_band', 'peak_band_count', 'lat', 'lng', 'step', 'recent_harm')
    profiles = [{k: p[k] for k in fields} for p in result['profiles'] if p['name'] in allowed]
    comparisons = [{**{k: p[k] for k in fields}, 'previous': p['previous'], 'change': p['change']}
                   for p in result['comparisons'] if p['name'] in allowed]
    return {**result, 'profiles': profiles, 'comparisons': comparisons, 'signals': []}
