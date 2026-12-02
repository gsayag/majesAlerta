"""Acciones preventivas: registrar qué se hizo, dónde y cuándo, y medir el efecto.

Cierra el ciclo dato → decisión → resultado. La evaluación compara la zona
antes y después del inicio de la acción, y contrasta ese cambio con el resto
del área en las mismas fechas (si todo bajó, la acción no explica la baja).
Es una lectura descriptiva: no prueba que la acción causó el cambio.
"""
import re
from datetime import date, timedelta

from analytics import BOUNDS, TYPES, VALID_STATUSES, harm, parse_time
from legal import family as legal_family
from insights import STEP, cell_info, cell_key

ACTION_STATUSES = {'pendiente':'Pendiente de evaluación','aprobada':'Aprobada','programada':'Programada',
 'en_ejecucion':'En ejecución','ejecutada':'Ejecutada','descartada':'Descartada',
 'planificada':'Planificada · registro anterior','en_curso':'En curso · registro anterior',
 'finalizada':'Finalizada · registro anterior','cancelada':'Cancelada · registro anterior'}
TRANSITIONS={'pendiente':{'aprobada','descartada'},'aprobada':{'programada','descartada'},
 'programada':{'en_ejecucion','descartada'},'en_ejecucion':{'ejecutada'},'ejecutada':set(),'descartada':set(),
 'planificada':{'aprobada','cancelada'},'en_curso':{'finalizada','cancelada'},'finalizada':set(),'cancelada':set()}
SOURCES = {'ia': 'Recomendada por IA', 'reglas': 'Recomendada por reglas', 'manual': 'Registrada manualmente'}
BANDS = ['00:00–05:59', '06:00–11:59', '12:00–17:59', '18:00–23:59']
DEFAULT_DAYS = 28  # 4 semanas, el plazo que usa el indicador de la IA
MIN_DAYS = 7
MIN_REPORTS = 5


def parse_zone(name):
    """'Celda E4' → clave de celda (col, fila). None si no corresponde al área."""
    m = re.fullmatch(r'Celda ([A-Z])(\d{1,2})', name or '')
    if not m:
        return None
    key = (ord(m.group(1)) - 65, int(m.group(2)) - 1)
    inside = (key[0] >= 0 and key[1] >= 0 and
              BOUNDS['west'] + key[0] * STEP <= BOUNDS['east'] and
              BOUNDS['south'] + key[1] * STEP <= BOUNDS['north'])
    return key if inside else None


def validate(data, today):
    """Valida una acción nueva. Devuelve el diccionario limpio o lanza ValueError."""
    zone = data.get('zone')
    if parse_zone(zone) is None:
        raise ValueError('Selecciona una zona válida del área.')
    title = data.get('title')
    if not isinstance(title, str) or not 6 <= len(title.strip()) <= 300:
        raise ValueError('Describe la acción en 6 a 300 caracteres.')
    responsible = data.get('responsible')
    if not isinstance(responsible, str) or not 2 <= len(responsible.strip()) <= 120:
        raise ValueError('Indica quién es responsable.')
    try:
        start = date.fromisoformat(data.get('start_date') or today.isoformat())
        end = date.fromisoformat(data['end_date']) if data.get('end_date') else start + timedelta(days=DEFAULT_DAYS - 1)
    except (TypeError, ValueError):
        raise ValueError('Usa fechas válidas (AAAA-MM-DD).')
    if start > today + timedelta(days=60) or start < today - timedelta(days=366):
        raise ValueError('La fecha de inicio debe estar dentro del último año o los próximos 60 días.')
    if end < start or (end - start).days > 365:
        raise ValueError('La fecha de fin debe ser posterior al inicio y dentro de un año.')
    band = str(data.get('band', 'all'))
    if band not in {'all', '0', '1', '2', '3'}:
        raise ValueError('Franja horaria no válida.')
    source = data.get('source', 'manual')
    if source not in SOURCES:
        raise ValueError('Origen no válido.')
    when = data.get('schedule', '')
    if not isinstance(when, str) or len(when) > 200:
        raise ValueError('El horario debe tener hasta 200 caracteres.')
    subtype, family = data.get('subtype', 'all'), data.get('family', 'all')
    if subtype not in {'all', *TYPES} or family not in {'all', 'robo', 'hurto'}:
        raise ValueError('Filtros de evaluación no válidos.')
    origins = {key: data.get(key) for key in ('origin_alert_id', 'origin_analysis_id')}
    if any(value is not None and (type(value) is not int or value < 1) for value in origins.values()):
        raise ValueError('Referencia de origen no válida.')
    return {'zone': zone, 'title': title.strip(), 'responsible': responsible.strip(), 'schedule': when.strip(),
            'start_date': start.isoformat(), 'end_date': end.isoformat(), 'band': band, 'source': source,
            'status': 'pendiente', 'subtype': subtype, 'family': family, **origins}


def _count(rows, key, band, first, last, inside, subtype='all', family='all', window=None):
    """Reportes validados y daño entre dos fechas (inclusive), dentro o fuera de la celda."""
    n = total = 0
    for r in rows:
        if r['status'] not in VALID_STATUSES:
            continue
        if subtype != 'all' and r['subtype'] != subtype:
            continue
        if family != 'all' and legal_family(r) != family:
            continue
        t = parse_time(r['occurred_at'])
        if window and (window.get('windows') or window.get('start_minute') is not None):
            from decision_engine import in_window
            choices=window.get('windows') or [window]
            match=next((w for w in choices if in_window(t,w.get('weekdays',[w.get('weekday')]),w['start_minute'],w['end_minute'])),None)
            if not match:continue
            if match['end_minute']<=match['start_minute'] and t.hour*60+t.minute<match['end_minute']:t-=timedelta(days=1)
        if not first <= t.date() <= last or (band != 'all' and t.hour // 6 != int(band)):
            continue
        if (cell_key(r) == key) != inside:
            continue
        n += 1
        total += harm(r)['score']
    return n, total


def _pct(before, after):
    return round((after - before) / before * 100, 1) if before else None


def evaluate(action, rows, today):
    """Compara la zona antes y después del inicio, frente al resto del área."""
    if action.get('status') in {'pendiente','aprobada','programada','descartada'}:
        return {'state':'sin_iniciar','verdict':'No hay ejecución documentada; no se atribuyen resultados a una propuesta.', 'days':0}
    start = date.fromisoformat(action['start_date'])
    if action.get('actual_started_at'):start=date.fromisoformat(action['actual_started_at'][:10])
    end = date.fromisoformat(action['end_date'])
    if action.get('actual_finished_at'):end=min(end,date.fromisoformat(action['actual_finished_at'][:10]))
    if today < start:
        return {'state': 'sin_iniciar', 'verdict': 'Aún no empieza.', 'days': 0}
    last = min(end, today-timedelta(days=1))
    days = (last - start).days + 1
    before_first, before_last = start - timedelta(days=days), start - timedelta(days=1)
    key = parse_zone(action['zone'])
    band = action['band']
    subtype, family = action.get('subtype', 'all'), action.get('family', 'all')
    import json
    window={'start_minute':action.get('start_minute'),'end_minute':action.get('end_minute'),
            'weekdays':json.loads(action.get('weekdays_json','[]')),'windows':json.loads(action.get('windows_json','[]'))}
    before, harm_before = _count(rows, key, band, before_first, before_last, True, subtype, family,window)
    after, harm_after = _count(rows, key, band, start, last, True, subtype, family,window)
    rest_before, _ = _count(rows, key, band, before_first, before_last, False, subtype, family,window)
    rest_after, _ = _count(rows, key, band, start, last, False, subtype, family,window)
    zone_pct, rest_pct = _pct(before, after), _pct(rest_before, rest_after)

    if days < MIN_DAYS:
        state, verdict = 'pronto', f'Muy pronto para evaluar: lleva {days} día(s); espera al menos {MIN_DAYS}.'
    elif before + after < MIN_REPORTS:
        state, verdict = 'pocos_datos', f'Pocos reportes ({before + after}) para sacar conclusiones.'
    elif after > before:
        state, verdict = 'empeora', 'Los reportes aumentaron en la zona: revisar o reforzar la acción.'
    elif zone_pct is None or rest_pct is None or rest_before + rest_after < MIN_REPORTS:
        state, verdict = 'sin_comparacion', 'No hay base suficiente para comparar el cambio con el resto del área.'
    elif zone_pct <= rest_pct - 20:
        state, verdict = 'mejora', 'Bajaron más que en el resto del área en las mismas fechas.'
    elif zone_pct >= rest_pct + 20:
        state, verdict = 'menor_descenso', 'La zona evolucionó menos favorablemente que el resto del área; revisar el contexto.'
    elif after < before:
        state, verdict = 'similar', 'Bajaron de forma similar al resto del área; no permite atribuir el cambio a la acción.'
    else:
        state, verdict = 'sin_cambio', 'Sin cambio en la zona.'
    return {'state': state, 'verdict': verdict, 'days': days,
            'window_before': [before_first.isoformat(), before_last.isoformat()],
            'window_after': [start.isoformat(), last.isoformat()],
            'before': before, 'after': after, 'change_pct': zone_pct,
            'harm_before': harm_before, 'harm_after': harm_after,
            'rest_before': rest_before, 'rest_after': rest_after, 'rest_change_pct': rest_pct,
            'relative_change_pp': round(zone_pct - rest_pct, 1) if zone_pct is not None and rest_pct is not None else None,
            'finished': today > end, 'complete_days': True, 'subtype': subtype, 'family': family}


def with_evaluation(actions, rows, today):
    result = []
    for a in actions:
        key = parse_zone(a['zone'])
        if key is None:
            result.append({**a, 'lat': None, 'lng': None, 'step': STEP, 'band_label': 'Revisar horario',
                           'evaluation': {'state': 'invalid_zone', 'verdict': 'La zona anterior está fuera del área actual; revisar su ubicación.', 'days': 0}})
            continue
        info = cell_info(key)
        result.append({**a, 'lat': info['lat'], 'lng': info['lng'], 'step': info['step'],
                       'band_label': BANDS[int(a['band'])] if a['band'] != 'all' else 'Todo el día',
                       'evaluation': evaluate(a, rows, today)})
    return result
