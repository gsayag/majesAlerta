"""Interpretación de los datos con IA: dónde y cómo actuar.

DBSCAN y el índice de daño dicen *dónde* se concentran los hechos. Este módulo
le entrega a Claude un resumen agregado (nunca descripciones, identificadores
ni coordenadas exactas) y le pide recomendaciones accionables por zona.

La IA es opcional: requiere `pip install anthropic` y credenciales
(ANTHROPIC_API_KEY o `ant auth login`). Sin eso, se usa un análisis por reglas
con el mismo formato, para que el demo funcione sin internet.
"""
import hashlib
import json
import os
import threading
import time
import copy
from collections import Counter, defaultdict

from analytics import TYPES, VALID_STATUSES, now, parse_time, selected
from insights import cell_info, cell_key, decision_alerts, enhanced_statistics
from legal import FAMILIES, classify

try:
    import anthropic
except ImportError:  # el demo funciona sin dependencias externas
    anthropic = None

MODEL = os.environ.get('MAJES_AI_MODEL', 'claude-opus-5-5')
CACHE_SECONDS = 30 * 60
CACHE_LIMIT = 128
ANALYSIS_VERSION = '3.0'
BANDS = ['00:00–05:59', '06:00–11:59', '12:00–17:59', '18:00–23:59']
WEEKDAYS = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']

SYSTEM = """Eres analista de prevención del delito para la Municipalidad Provincial de Caylloma, distrito de Majes (Arequipa, Perú). Trabajas con el Serenazgo, la Policía Nacional (comisaría de El Pedregal), juntas vecinales y comerciantes.

Recibirás un resumen agregado de reportes ciudadanos de hurtos y robos ya revisados por personas. Las zonas son celdas aproximadas de unos 640 × 670 m, no barrios oficiales. El índice de daño pondera el valor de lo sustraído, la violencia o amenaza, el uso de arma y las lesiones; ordena mejor que contar reportes, porque un robo de vehículo pesa más que dos hurtos menores. Las figuras legales (Código Penal, arts. 185-189 y 444) son sugerencias de clasificación, no calificaciones fiscales.

Tu tarea es interpretar los datos y decirle a quien administra dónde y cómo actuar primero:
- Prioriza como máximo 5 zonas. Usa exactamente los nombres de zona recibidos.
- Para cada zona da un diagnóstico breve que cite las cifras (reportes, índice de daño, franja, figura legal predominante) y de 2 a 4 acciones preventivas concretas, con responsable (Serenazgo, PNP, Municipalidad, juntas vecinales, comerciantes) y momento (días y franja).
- Ajusta la acción al patrón: los robos con violencia piden presencia policial y patrullaje en la franja crítica; los hurtos piden prevención situacional (iluminación, cámaras, cierre de accesos, campañas de cuidado de pertenencias); los hechos contra vehículos piden control de estacionamientos y puntos de control; los de vivienda, coordinación con juntas vecinales.
- Propón un indicador simple para comprobar en 4 semanas si la acción funcionó.
- Revisa las acciones ya registradas y su resultado medido. No repitas una acción que ya está en curso en la misma zona: si funciona, recomienda mantenerla; si los reportes aumentaron o no se distingue efecto, propón ajustarla o cambiarla. Recuerda que el resultado es descriptivo y no prueba causalidad.
- Señala los patrones generales (días, horas, tendencia frente al periodo anterior) y las limitaciones: muestras pequeñas, reportes sin revisar y que los reportes ciudadanos tienen subregistro.

No predigas quién cometerá delitos, no señales personas ni grupos sociales y no recomiendes medidas que vulneren derechos. Si los datos son escasos, dilo y recomienda recolectar más antes de mover recursos. Escribe en español claro y directo, sin jerga."""

SCHEMA = {
    'type': 'object',
    'properties': {
        'resumen': {'type': 'string'},
        'zonas_prioritarias': {'type': 'array', 'items': {
            'type': 'object',
            'properties': {
                'zona': {'type': 'string'},
                'prioridad': {'type': 'string', 'enum': ['alta', 'media', 'baja']},
                'diagnostico': {'type': 'string'},
                'acciones': {'type': 'array', 'items': {
                    'type': 'object',
                    'properties': {'accion': {'type': 'string'}, 'responsable': {'type': 'string'},
                                   'cuando': {'type': 'string'}},
                    'required': ['accion', 'responsable', 'cuando'], 'additionalProperties': False}},
                'indicador': {'type': 'string'},
            },
            'required': ['zona', 'prioridad', 'diagnostico', 'acciones', 'indicador'],
            'additionalProperties': False}},
        'patrones': {'type': 'array', 'items': {'type': 'string'}},
        'limitaciones': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['resumen', 'zonas_prioritarias', 'patrones', 'limitaciones'],
    'additionalProperties': False,
}

_cache = {}
_lock = threading.Lock()


def ai_available():
    """El SDK está instalado. Las credenciales se comprueban al llamar."""
    return anthropic is not None


def safe_action(action):
    """Convierte textos internos en categorías cerradas antes de consultar al proveedor."""
    title = action.get('title', '').casefold()
    categories = [('patrull', 'Patrullaje'), ('alumbr', 'Revisión de alumbrado'),
                  ('ilumina', 'Revisión de alumbrado'), ('cámara', 'Revisión de cámaras'),
                  ('camara', 'Revisión de cámaras'), ('campaña', 'Campaña preventiva'),
                  ('vecinal', 'Coordinación vecinal'), ('estacion', 'Revisión de estacionamientos')]
    category = next((label for token, label in categories if token in title), 'Acción preventiva registrada')
    allowed_roles = {'Serenazgo', 'PNP', 'Serenazgo y PNP', 'Municipalidad', 'Juntas vecinales',
                     'Comerciantes', 'Municipalidad y juntas vecinales', 'Comerciantes y Serenazgo'}
    role = action.get('responsible', '')
    evaluation = action.get('evaluation', {})
    states = {'mejora', 'similar', 'sin_cambio', 'empeora', 'pocos_datos', 'pronto',
              'sin_iniciar', 'sin_comparacion', 'menor_descenso'}
    return {'zona': action['zone'], 'accion': category,
            'responsable': role if role in allowed_roles else 'Responsable interno',
            'estado': action['status'], 'desde': action['start_date'], 'hasta': action['end_date'],
            'franja': action['band_label'],
            'resultado': evaluation.get('state') if evaluation.get('state') in states else 'sin_comparacion',
            'reportes_antes': evaluation.get('before'), 'reportes_durante': evaluation.get('after')}


def build_context(rows, days=30, subtype='all', band='all', family='all', clock=None, actions=None):
    """Resumen agregado que se envía a la IA. Sin texto libre ni datos individuales."""
    clock = clock or now()
    s = enhanced_statistics(rows, days, subtype, band, clock)
    alerts = decision_alerts(rows, days, subtype, band, clock)
    current = selected([r for r in rows if r['status'] in VALID_STATUSES], days, subtype, band, clock)
    by_cell = defaultdict(list)
    for r in current:
        by_cell[cell_info(cell_key(r))['name']].append(r)
    recurrence = {c['name']: c for c in s['recurrence']}

    zones = []
    for z in alerts['zones'][:12]:
        items = by_cell.get(z['name'], [])
        hours = Counter(parse_time(r['occurred_at']).hour // 6 for r in items)
        kinds = Counter(r['subtype'] for r in items)
        figures = Counter(classify(r)['label'] for r in items)
        rec = recurrence.get(z['name'])
        zones.append({
            'zona': z['name'], 'reportes': z['count'], 'indice_dano': z['harm'], 'nivel_por_reglas': z['level'],
            'eventos_graves': z['critical'], 'robos': z['robos'], 'hurtos': z['hurtos'],
            'figuras_legales': dict(figures.most_common()),
            'franja_predominante': BANDS[hours.most_common(1)[0][0]] if hours else None,
            'reportes_franja_predominante': hours.most_common(1)[0][1] if hours else 0,
            'modalidad_predominante': TYPES[kinds.most_common(1)[0][0]] if kinds else None,
            'semanas_con_3_o_mas': rec['publishable_weeks'] if rec else 0,
            'cambio_vs_periodo_anterior': rec['change'] if rec else None,
            '_mapa': {'lat': z['lat'], 'lng': z['lng'], 'step': z['step']},
        })
    slots = sorted(((s['matrix'][d][h], d, h) for d in range(7) for h in range(24)), reverse=True)
    return {
        'area': 'El Pedregal, distrito de Majes (Arequipa) · área ilustrativa',
        'datos_ficticios': True,
        'periodo': {'desde': s['period']['start'], 'hasta': s['period']['end'], 'dias': days},
        'filtros': {'modalidad': TYPES.get(subtype, 'Todas'), 'franja': BANDS[int(band)] if band != 'all' else 'Todas',
                    'tipo': FAMILIES.get(family, 'Hurtos y robos')},
        'totales': {'validados': s['total'], 'periodo_anterior': s['previous_total'], 'cambio_pct': s['change_pct']},
        'figuras_legales': [{'figura': f"{x['label']} ({x['article']})", 'reportes': x['count']} for x in s['legal'] if x['count']],
        'modalidades': [{'modalidad': m['label'], 'reportes': m['count']} for m in s['modalities']],
        'franjas_horarias': [{'franja': BANDS[i], 'reportes': n} for i, n in enumerate(s['hours'])],
        'horas_pico': [{'dia': WEEKDAYS[d], 'hora': f'{h:02d}:00', 'reportes': n} for n, d, h in slots[:5] if n],
        'zonas': zones,
        'agrupaciones_dbscan': [{'nombre': c['name'], 'reportes': c['count'], 'desde': c['first_date'], 'hasta': c['last_date'],
                                 'modalidad_principal': max(c['modalities'], key=lambda m: m['count'])['label'],
                                 'franja_principal': BANDS[c['hours'].index(max(c['hours']))]}
                                for c in s['cluster_details']],
        'eventos_graves': {'total': alerts['individual_total'], 'sin_revisar': alerts['individual_pending']},
        'acciones_registradas': [safe_action(a)
                                 for a in (actions or []) if a['status'] != 'cancelada'][:15],
    }


def _public(context):
    """Contexto sin las claves internas que solo usa el mapa."""
    return {**context, 'zonas': [{k: v for k, v in z.items() if not k.startswith('_')} for z in context['zonas']]}


def ask_claude(context):
    client = anthropic.Anthropic()
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        # Si el modelo declina la solicitud, la API la reintenta con el modelo recomendado.
        betas=['server-side-fallback-2026-07-01'],
        fallbacks='default',
        output_config={'effort': 'high', 'format': {'type': 'json_schema', 'schema': SCHEMA}},
        system=SYSTEM,
        messages=[{'role': 'user', 'content': 'Datos agregados del periodo, en JSON:\n'
                   + json.dumps(_public(context), ensure_ascii=False, indent=1)}],
    )
    if response.stop_reason == 'refusal':
        raise RuntimeError('La IA declinó la solicitud.')
    if response.stop_reason == 'max_tokens':
        raise RuntimeError('La respuesta de la IA quedó incompleta.')
    text = next(b.text for b in response.content if b.type == 'text')
    return json.loads(text), response.model


def rules_analysis(context):
    """Mismo formato que la IA, con reglas fijas. Se usa cuando la IA no está disponible."""
    zones = []
    for z in context['zonas'][:5]:
        if z['nivel_por_reglas'] == 'vigilancia' and len(zones) >= 3:
            continue
        robos = z['robos'] > z['hurtos']
        band = z['franja_predominante'] or 'la franja con más hechos'
        actions = []
        if robos:
            actions.append({'accion': 'Patrullaje mixto Serenazgo-PNP con presencia visible', 'responsable': 'Serenazgo y PNP',
                            'cuando': f'Todos los días, {band}'})
        else:
            actions.append({'accion': 'Campaña de prevención y cuidado de pertenencias con vecinos y comercios',
                            'responsable': 'Municipalidad y juntas vecinales', 'cuando': 'Próximas 2 semanas'})
        if band.startswith('18') or band.startswith('00'):
            actions.append({'accion': 'Inspeccionar el alumbrado y documentar si requiere reparación', 'responsable': 'Municipalidad',
                            'cuando': 'Esta semana'})
        kind = z['modalidad_predominante'] or ''
        if 'Vehículo' in kind:
            actions.append({'accion': 'Puntos de control y estacionamientos vigilados', 'responsable': 'PNP y Serenazgo',
                            'cuando': band})
        elif 'vivienda' in kind:
            actions.append({'accion': 'Activar alarma comunitaria y rondas con la junta vecinal', 'responsable': 'Juntas vecinales',
                            'cuando': band})
        elif 'negocio' in kind:
            actions.append({'accion': 'Coordinar con comerciantes un canal de alerta y cámaras', 'responsable': 'Comerciantes y Serenazgo',
                            'cuando': 'Horario de atención'})
        if z['semanas_con_3_o_mas'] >= 2:
            actions.append({'accion': 'Mantener la intervención al menos 4 semanas: el patrón es recurrente',
                            'responsable': 'Municipalidad', 'cuando': 'Próximas 4 semanas'})
        current = [a for a in context['acciones_registradas'] if a['zona'] == z['zona'] and a['estado'] in {'en_curso', 'planificada'}]
        if current:
            a = current[0]
            keep = 'Revisar continuidad' if a['resultado'] == 'mejora' else 'Revisar y ajustar'
            actions.insert(0, {'accion': f"{keep}: {a['accion']} ({a['resultado']})", 'responsable': a['responsable'],
                               'cuando': f"Hasta {a['hasta']}"})
        level = 'alta' if z['nivel_por_reglas'] == 'alta' else 'media' if z['nivel_por_reglas'] == 'media' else 'baja'
        figure = next(iter(z['figuras_legales']), 'sin figura')
        zones.append({
            'zona': z['zona'], 'prioridad': level,
            'diagnostico': f"{z['reportes']} reportes con índice de daño {z['indice_dano']}; "
                           f"{z['robos']} robos y {z['hurtos']} hurtos (predomina {figure}). "
                           f"Franja con más hechos: {band}." + (f" {z['eventos_graves']} eventos graves." if z['eventos_graves'] else ''),
            'acciones': actions[:4],
            'indicador': f"Comparar reportes revisados en {z['zona']} durante {band}, "
                         "en los 28 días completos de la acción y los 28 días anteriores, con los mismos filtros. "
                         "La referencia se calcula al registrar la acción; no atribuye causalidad.",
        })
    decisions=context.get('motor_analitico',{}).get('decisiones')
    if decisions is not None:
        known={z['zona']:z for z in zones}
        for decision in decisions:
            z=known.get(decision['zone'])
            if z is None:continue
            z['diagnostico']=decision['problem']+'. '+ ' '.join(decision['reasons'])
            z['prioridad']=decision['priority'] if decision['priority'] in {'alta','media','baja'} else 'alta' if decision['priority']=='critica' else 'baja'
            windows=decision['windows']
            schedule='; '.join(w['day']+' '+w['intervention_start']+'-'+w['intervention_end'] for w in windows) or 'Horario por validar'
            z['acciones']=[{'accion':decision['action'],'responsable':decision['suggested_area'],'cuando':schedule}]
    t = context['totales']
    patterns = []
    if context['horas_pico']:
        p = context['horas_pico'][0]
        patterns.append(f"El momento con más hechos es el {p['dia']} a las {p['hora']} ({p['reportes']} reportes).")
    if t['cambio_pct'] is not None:
        patterns.append(f"Frente al periodo anterior, los reportes cambiaron {t['cambio_pct']:+.1f}% ({t['periodo_anterior']} → {t['validados']}).")
    if context['figuras_legales']:
        top = max(context['figuras_legales'], key=lambda x: x['reportes'])
        patterns.append(f"La figura legal más frecuente es {top['figura']} con {top['reportes']} reportes.")
    engine = context.get('motor_analitico', {})
    for p in engine.get('preventivo', [])[:5]:
        patterns.append(f"{p['zona']}: {p['semanas_recurrentes']} de cuatro semanas completas con recurrencia; "
                        f"tendencia por reglas {p['tendencia']}. La comparación preventiva excluye hoy.")
    limits = ['Análisis por reglas fijas: no interpreta el contexto como lo haría la IA.',
              'Datos ficticios del demo; los reportes ciudadanos tienen subregistro.',
              'Las reglas son descriptivas y sus umbrales requieren validación; no estiman riesgo individual.']
    prediction = engine.get('predictivo', {})
    if not prediction.get('available'):
        limits.append(prediction.get('reason', 'No hay un pronóstico validado disponible para esta consulta.'))
    elif prediction.get('experimental'):
        limits.append('Proyección experimental con datos sintéticos, sin validez operativa.')
    if context['eventos_graves']['sin_revisar']:
        limits.append(f"Hay {context['eventos_graves']['sin_revisar']} eventos graves sin revisar que aún no cuentan en las zonas.")
    if t['validados'] < 20:
        limits.append('Hay pocos reportes validados: conviene recolectar más antes de mover recursos.')
    summary = (f"{t['validados']} reportes validados entre {context['periodo']['desde']} y {context['periodo']['hasta']}. "
               + (f"La zona prioritaria es {zones[0]['zona']}." if zones else 'Ninguna zona supera los umbrales.'))
    return {'resumen': summary, 'zonas_prioritarias': zones, 'patrones': patterns, 'limitaciones': limits,
            'preventivo': engine.get('preventivo', []), 'reactivo': engine.get('reactivo', {}),
            'predictivo': prediction, 'confiabilidad': engine.get('confiabilidad', 'Cobertura no registrada; interpretar con cautela.')}


def _fingerprint(rows, actions):
    data = [sorted(rows, key=lambda r: r['id']), sorted(actions or [], key=lambda a: a['id'])]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def grounded_analysis(analysis, context):
    """El motor conserva todas las cifras; el LLM solo propone acciones revisables."""
    baseline = rules_analysis(context)
    if context.get('motor_analitico',{}).get('decisiones') is not None:
        baseline['limitaciones'][0]='Acciones, horarios y prioridades definidos por el motor y su evidencia; el proveedor no los reemplaza.'
        return baseline
    proposals = analysis['zonas_prioritarias']
    if not isinstance(proposals, list):
        raise ValueError('Formato de zonas no válido.')
    known = {z['zona']: z for z in baseline['zonas_prioritarias']}
    for proposal in proposals[:5]:
        if not isinstance(proposal, dict):
            raise ValueError('Zona no válida.')
        target = known.get(proposal.get('zona'))
        if target is None:
            continue
        suggestions = proposal.get('acciones')
        if not isinstance(suggestions, list):
            raise ValueError('Formato de acciones no válido.')
        clean = []
        for action in suggestions[:4]:
            if not isinstance(action, dict) or any(not isinstance(action.get(k), str) or not 1 <= len(action[k]) <= 600
                                                   for k in ('accion', 'responsable', 'cuando')):
                raise ValueError('Acción no válida.')
            clean.append({k: action[k] for k in ('accion', 'responsable', 'cuando')})
        if clean:
            target['acciones'] = clean
    baseline['limitaciones'][0] = 'Cifras y patrones calculados por el sistema; acciones propuestas por IA y sujetas a revisión humana.'
    return baseline


def analyze(rows, days=30, subtype='all', band='all', family='all', refresh=False, clock=None, actions=None, zone='all', analytical=None):
    clock = clock or now()
    if zone != 'all':
        rows = [r for r in rows if cell_info(cell_key(r))['name'] == zone]
        actions = [a for a in (actions or []) if a['zone'] == zone]
    analytical_hash = hashlib.sha256(json.dumps(analytical or {}, sort_keys=True).encode()).hexdigest()
    key = (ANALYSIS_VERSION, MODEL, clock.date().isoformat(), days, subtype, band, family, zone, _fingerprint(rows, actions), analytical_hash)
    with _lock:
        expired = [k for k, v in _cache.items() if time.time() - v['_at'] >= CACHE_SECONDS]
        for k in expired:
            del _cache[k]
        hit = _cache.get(key)
        if hit and not refresh and time.time() - hit['_at'] < CACHE_SECONDS:
            return {**copy.deepcopy({k: v for k, v in hit.items() if k != '_at'}), 'cached': True}
    # Las consultas de red no bloquean otros análisis ni lecturas de caché.
    context = build_context(rows, days, subtype, band, family, clock, actions)
    if analytical:
        context['motor_analitico'] = analytical
    context['filtros']['zona'] = zone
    source, model, notice = 'reglas', None, None
    if not context['zonas']:
        analysis = rules_analysis(context)
        notice = 'No hay zonas con datos suficientes; no se consultó a la IA.'
    elif anthropic is None:
        analysis = rules_analysis(context)
        notice = 'IA no instalada: ejecuta «pip install anthropic» y configura ANTHROPIC_API_KEY.'
    else:
        try:
            proposal, model = ask_claude(context)
            analysis = grounded_analysis(proposal, context)
            source = 'claude'
        except anthropic.AuthenticationError:
            analysis, notice = rules_analysis(context), 'Credenciales de IA no válidas o ausentes.'
        except anthropic.RateLimitError:
            analysis, notice = rules_analysis(context), 'La IA está saturada. Intenta de nuevo en un minuto.'
        except anthropic.APIConnectionError:
            analysis, notice = rules_analysis(context), 'Sin conexión con la IA.'
        except anthropic.APIStatusError as e:
            analysis, notice = rules_analysis(context), f'La IA respondió con error {e.status_code}.'
        except (RuntimeError, ValueError, KeyError, TypeError, StopIteration):
            analysis, notice = rules_analysis(context), 'No se pudo validar la respuesta de la IA.'
        if notice:
            notice += ' Se muestra el análisis por reglas.'
    cells = {z['zona']: {'name': z['zona'], 'count': z['reportes'], **z['_mapa']} for z in context['zonas']}
    result = {'source': source, 'model': model, 'notice': notice, 'generated_at': clock.isoformat(),
              'analysis_version': ANALYSIS_VERSION, 'zone': zone,
              'analysis': analysis, 'context': _public(context),
              'map_cells': [cells[z['zona']] for z in analysis['zonas_prioritarias'] if z['zona'] in cells]}
    with _lock:
        if len(_cache) >= CACHE_LIMIT and key not in _cache:
            del _cache[min(_cache, key=lambda k: _cache[k]['_at'])]
        _cache[key] = {**result, '_at': time.time()}
    return {**copy.deepcopy(result), 'cached': False}
