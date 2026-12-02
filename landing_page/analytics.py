"""Análisis descriptivo del demo. Solo biblioteca estándar de Python."""
import math
from collections import Counter
from datetime import datetime, timedelta, timezone

LIMA = timezone(timedelta(hours=-5))
# Ventana ilustrativa de El Pedregal, Majes. No es el límite administrativo.
BOUNDS = {"south": -16.380, "north": -16.335, "west": -72.212, "east": -72.160}
CENTER = {"lat": -16.357, "lng": -72.187}
# Qué o a quién afectó el hecho. La figura legal (hurto o robo) se clasifica aparte, en legal.py.
TYPES = {"persona": "A una persona", "negocio": "A un negocio", "vivienda": "A una vivienda", "vehiculo": "Vehículo o autopartes"}
STATUSES = {"recibido": "Recibido", "validado": "Validado", "cerrado": "Cerrado", "duplicado": "Duplicado", "descartado": "Descartado"}
VALID_STATUSES = {"validado", "cerrado"}

# UIT por vigencia: DS 301-2025-EF, S/ 5 500 para 2026.
# El 10% de la UIT separa la falta por hurto (Art. 444) del hurto simple (Art. 185).
UIT_YEAR = 2026
UIT = 5500
UIT_VALUES = {2025: 5350, 2026: 5500}
FALTA_LIMIT = round(UIT * 0.10)

# Valor aproximado de lo sustraído, en soles.
VALUE_BANDS = {"sin_dato": "No indicado", "bajo": f"Hasta S/ {FALTA_LIMIT} (10% de la UIT)",
               "medio": f"S/ {FALTA_LIMIT + 1} a S/ 2 000", "alto": "S/ 2 001 a S/ 10 000", "muy_alto": "Más de S/ 10 000"}


def value_label(report):
    """Conserva el significado de rangos capturados con la UIT anterior."""
    year = report.get('value_basis_year', UIT_YEAR)
    limit = round(UIT_VALUES.get(year, UIT) * .1)
    labels = {**VALUE_BANDS, 'bajo': f'Hasta S/ {limit}', 'medio': f'S/ {limit + 1} a S/ 2 000'}
    return labels[value_band(report)] + (f' (referencia {year})' if value_band(report) in {'bajo', 'medio'} else '')

# Pesos del índice de daño. Un robo menor vale 1; un robo de vehículo de alto valor vale 6 o más.
# Son supuestos explícitos del demo (pendiente calibrar con expertos, p. ej. AHP), no un estándar.
HARM_VALUE = {"sin_dato": 0, "bajo": 0, "medio": 1, "alto": 3, "muy_alto": 5}
HARM_WEAPON = 3
HARM_INJURY = 4
HARM_FORCE = 2  # violencia o amenaza: lo que distingue un robo de un hurto
CRITICAL_HARM = 6


def now():
    return datetime.now(LIMA)


def parse_time(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LIMA)
    return dt.astimezone(LIMA)


def distance(a, b):
    """Distancia de Haversine, en metros."""
    p1, p2 = math.radians(a['lat']), math.radians(b['lat'])
    dp = p2 - p1
    dl = math.radians(b['lng'] - a['lng'])
    h = math.sin(dp / 2)**2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2)**2
    return 6371000 * 2 * math.asin(math.sqrt(min(1, max(0, h))))


def dbscan(rows, eps=250, min_samples=4):
    """DBSCAN espacial con Haversine. Incluye el punto en min_samples.

    Implementación O(n²) para muestras pequeñas; no usar a escala municipal.
    -1 = ruido, None = no visitado. El periodo se filtra antes de agrupar.
    """
    labels = [None] * len(rows)
    if eps > 0 and all(BOUNDS['south'] <= r['lat'] <= BOUNDS['north'] and BOUNDS['west'] <= r['lng'] <= BOUNDS['east'] for r in rows):
        # En el área de Majes, 100 km/grado es una cota conservadora en ambos ejes.
        # El índice solo reduce candidatos; la decisión final siempre usa Haversine.
        step = eps/100000
        buckets = {}
        for i, r in enumerate(rows):
            key = (math.floor(r['lat']/step), math.floor(r['lng']/step))
            buckets.setdefault(key, []).append(i)
        neighbors = []
        for r in rows:
            x, y = math.floor(r['lat']/step), math.floor(r['lng']/step)
            candidates = sorted(j for dx in (-1,0,1) for dy in (-1,0,1) for j in buckets.get((x+dx,y+dy), []))
            neighbors.append([j for j in candidates if distance(r, rows[j]) <= eps])
    else:
        neighbors = [[j for j, b in enumerate(rows) if distance(a, b) <= eps] for a in rows]
    cluster = 0
    for i in range(len(rows)):
        if labels[i] is not None:
            continue
        if len(neighbors[i]) < min_samples:
            labels[i] = -1
            continue
        labels[i] = cluster
        queue = list(neighbors[i])
        enqueued = set(queue)
        for j in queue:
            if labels[j] == -1:
                labels[j] = cluster
            if labels[j] is not None:
                continue
            labels[j] = cluster
            if len(neighbors[j]) >= min_samples:
                for k in neighbors[j]:
                    if k not in enqueued:
                        queue.append(k)
                        enqueued.add(k)
        cluster += 1
    return labels


def spatial_index(rows):
    buckets = {}
    for r in rows:
        key = (math.floor(r['lat']/.003), math.floor(r['lng']/.003))
        buckets.setdefault(key, []).append(r)
    return {'buckets': buckets, 'rows': rows}


def spatial_candidates(index, report):
    if not (BOUNDS['south'] <= report['lat'] <= BOUNDS['north'] and BOUNDS['west'] <= report['lng'] <= BOUNDS['east']):
        return index['rows']
    x, y = math.floor(report['lat']/.003), math.floor(report['lng']/.003)
    return [r for dx in (-1,0,1) for dy in (-1,0,1) for r in index['buckets'].get((x+dx,y+dy), [])]


def value_band(report):
    """Conserva el valor declarado; la modalidad no permite imputar un importe."""
    band = report.get('value_band') or 'sin_dato'
    if band not in VALUE_BANDS:
        band = 'sin_dato'
    return band


def harm(report):
    """Índice de daño del reporte: 1 base + valor perdido + violencia."""
    parts = [
        {"label": "Base", "points": 1},
        {"label": "Valor de lo sustraído", "points": HARM_VALUE[value_band(report)]},
        {"label": "Violencia o amenaza", "points": HARM_FORCE if report.get('force') in {'amenaza', 'violencia'} else 0},
        {"label": "Arma reportada", "points": HARM_WEAPON if report.get('weapon') else 0},
        {"label": "Lesión reportada", "points": HARM_INJURY if report.get('injury') else 0},
    ]
    return {"score": sum(p['points'] for p in parts), "parts": parts}


def critical_reasons(report):
    """Motivos por los que un solo reporte merece alerta, sin esperar a que se acumulen."""
    reasons = []
    if report.get('weapon'):
        reasons.append('Arma reportada; verificar peligro actual')
    if report.get('injury'):
        reasons.append('Lesión reportada')
    if report.get('subtype') == 'vehiculo':
        reasons.append('Hecho contra vehículo o autopartes; verificar alcance y valor')
    if value_band(report) == 'muy_alto' and report.get('subtype') != 'vehiculo':
        reasons.append('Pérdida mayor a S/ 10 000')
    if harm(report)['score'] >= CRITICAL_HARM and not reasons:
        reasons.append(f'Índice de daño ≥ {CRITICAL_HARM}')
    return reasons


def priority(report, all_rows, clock=None):
    """Reglas ilustrativas para ordenar revisión, NO una predicción de delito."""
    clock = clock or now()
    event = parse_time(report['occurred_at'])
    age = max(0, (clock - event).total_seconds() / 3600)
    recent = 15 if age <= 24 else 8 if age <= 168 else 0
    close = sum(1 for r in all_rows if r['id'] != report['id'] and r['status'] in VALID_STATUSES
                and 0 <= (event - parse_time(r['occurred_at'])).total_seconds() <= 604800
                and distance(report, r) <= 250)
    parts = [
        {"label": "Base de revisión", "points": 10},
        {"label": "Arma reportada", "points": 30 if report['weapon'] else 0},
        {"label": "Lesión reportada", "points": 15 if report['injury'] else 0},
        {"label": "Valor de lo sustraído", "points": {"alto": 10, "muy_alto": 15, "medio": 5}.get(value_band(report), 0)},
        {"label": "Recencia del hecho", "points": recent},
        {"label": "Recurrencia cercana (7 días)", "points": min(15, close * 3)},
    ]
    score = sum(p['points'] for p in parts)
    return {"score": score, "level": "alta" if score >= 60 else "media" if score >= 30 else "baja", "parts": parts}


def duplicate_candidates(report, rows):
    """Solo candidatos: misma modalidad, <=100 m, <=30 min. Requiere revisión."""
    return [r['id'] for r in rows if r['id'] != report['id'] and r['status'] not in {'duplicado', 'descartado'}
            and r['subtype'] == report['subtype'] and distance(report, r) <= 100
            and abs((parse_time(report['occurred_at']) - parse_time(r['occurred_at'])).total_seconds()) <= 1800]


def selected(rows, days=30, subtype='all', band='all', clock=None, previous=False):
    clock = clock or now()
    end = clock.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    if previous:
        end -= timedelta(days=days)
    start = end - timedelta(days=days)
    result = []
    for r in rows:
        t = parse_time(r['occurred_at'])
        if not start <= t < end or (subtype != 'all' and r['subtype'] != subtype):
            continue
        if band != 'all' and t.hour // 6 != int(band):
            continue
        result.append(r)
    return result


def statistics(rows, days=30, subtype='all', band='all', clock=None, *, include_labels=False):
    clock = clock or now()
    verified = [r for r in rows if r['status'] in VALID_STATUSES]
    current = selected(verified, days, subtype, band, clock)
    previous = selected(verified, days, subtype, band, clock, True)
    # Cada celda pública representa ~640 x 670 m, no una dirección individual.
    step = .006
    grouped = {}
    for r in current:
        col = math.floor((r['lng'] - BOUNDS['west']) / step)
        row = math.floor((r['lat'] - BOUNDS['south']) / step)
        grouped.setdefault((col, row), []).append(r)
    cells = []
    for (col, row), items in sorted(grouped.items()):
        if len(items) < 3:
            continue
        cells.append({"name": f"Celda {chr(65 + col)}{row + 1}", "count": len(items),
                      "harm": sum(harm(r)['score'] for r in items),
                      "lat": BOUNDS['south'] + (row + .5) * step,
                      "lng": BOUNDS['west'] + (col + .5) * step, "step": step})
    cells.sort(key=lambda c: (-c['count'], c['name']))
    timeline = Counter(parse_time(r['occurred_at']).date().isoformat() for r in current)
    start = clock.date() - timedelta(days=days - 1)
    hours = [sum(1 for r in current if parse_time(r['occurred_at']).hour // 6 == h) for h in range(4)]
    modalities = [{"key": k, "label": v, "count": sum(r['subtype'] == k for r in current)} for k, v in TYPES.items()]
    labels = dbscan(current)
    clusters = len(set(labels) - {-1})
    result = {
        "total": len(current), "previous_total": len(previous),
        "change_pct": round((len(current) - len(previous)) / len(previous) * 100, 1) if previous else None,
        "days": days, "generated_at": clock.isoformat(), "synthetic": True,
        "clusters": clusters, "noise": labels.count(-1), "cells": cells,
        "visible_reports": sum(c['count'] for c in cells),
        "suppressed_reports": len(current) - sum(c['count'] for c in cells),
        "peak_band": hours.index(max(hours)) if current else None, "hours": hours,
        "modalities": modalities,
        "timeline": [{"date": (start + timedelta(days=i)).isoformat(), "count": timeline[(start + timedelta(days=i)).isoformat()]} for i in range(days)],
        "method": {"algorithm": "DBSCAN", "eps_meters": 250, "min_samples": 4, "grid_degrees": step, "min_public_count": 3},
    }
    if include_labels:
        result['_labels'] = labels
    return result
