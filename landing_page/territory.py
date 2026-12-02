"""Consulta territorial coherente, con supresión espacial y explicación verificable."""
from collections import Counter

from analytics import VALID_STATUSES, now, parse_time, selected
from insights import cell_info, cell_key, enhanced_statistics
from actions import parse_zone

WEEKDAYS = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
BANDS = ['00:00–05:59', '06:00–11:59', '12:00–17:59', '18:00–23:59']


def validate_zone(zone):
    if not isinstance(zone, str) or (zone != 'all' and parse_zone(zone) is None):
        raise ValueError('Zona no válida.')
    return zone


def territorial_statistics(rows, days=30, subtype='all', band='all', clock=None, *, zone='all', family='all'):
    clock = clock or now()
    validate_zone(zone)
    overview = enhanced_statistics(rows, days, subtype, band, clock)
    options = sorted(overview['cells'], key=lambda c: c['name'])
    if zone == 'all':
        s, scoped = overview, rows
    else:
        if zone not in {c['name'] for c in options}:
            raise ValueError('La zona no tiene suficientes reportes publicables para estos filtros. Selecciona Todas las zonas.')
        scoped = [r for r in rows if cell_info(cell_key(r))['name'] == zone]
        s = enhanced_statistics(scoped, days, subtype, band, clock)
        # Nunca publicar 0–2 reportes históricos espaciales por esta nueva ruta.
        if s['previous_total'] < 3:
            s.update(previous_total=None, change_pct=None, difference=None)
            for point in s['timeline']:
                point['previous_count'] = None
    current = selected([r for r in scoped if r['status'] in VALID_STATUSES], days, subtype, band, clock)
    day_counts = Counter(parse_time(r['occurred_at']).weekday() for r in current)
    patterns = []
    if current:
        peak = s['peak_band']
        patterns.append(f"La franja {BANDS[peak]} reúne {s['hours'][peak]} de {s['total']} reportes revisados.")
        day, count = day_counts.most_common(1)[0]
        patterns.append(f"El {WEEKDAYS[day]} acumula {count} reportes del periodo; es un conteo, no una tasa por día observado.")
    if s['change_pct'] is not None:
        patterns.append(f"Cambio observado: {s['previous_total']} → {s['total']} reportes ({s['change_pct']:+.1f} %). No demuestra una tendencia sostenida.")
    scope_label = 'Todas las zonas' if zone == 'all' else zone
    recommendations = []
    if current:
        recommendations.append({'action': 'Revisar los registros y las condiciones locales en la franja predominante antes de decidir una intervención.',
                                'evidence': f"{s['hours'][s['peak_band']]} de {s['total']} reportes en {BANDS[s['peak_band']]}."})
    s.update(zone=zone, family=family, zone_options=options, map_cells=overview['cells'],
             coverage={'status': 'unknown', 'observed_days': None,
                       'message': 'La cobertura de captación no está registrada. Cero reportes no equivale a ausencia de hechos.'},
             forecast={'available': False, 'reason': 'No existe un modelo predictivo validado con datos históricos reales.'},
             interpretation={'scope': scope_label,
                             'summary': f"{s['total']} reportes revisados en {scope_label}, del {s['period']['start']} al {s['period']['end']}.",
                             'patterns': patterns, 'recommendations': recommendations,
                             'limitations': ['Datos ficticios. Las celdas no son barrios oficiales.',
                                             'La comparación incluye el día actual incompleto; la cobertura histórica es desconocida.',
                                             'Los pesos de daño y la recurrencia son reglas ilustrativas; no son probabilidades.']})
    return s
