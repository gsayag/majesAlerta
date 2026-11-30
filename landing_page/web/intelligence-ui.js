import {preventiveDecisions,reactiveQueue,interventionPlan,attachDecisionForms,horizonResult} from './decisions-ui.js';
import {escapeHtml as esc, dataTable, radarChart, zoneComparison, forecastChart, signalChart} from './charts.js';
import {createRequestGate} from './query-state.js';
import {purposes, preventiveReading, reactiveReading, predictiveReading, shortDate} from './intelligence-reading.js';

const panel=(title,body,sub='')=>`<section class="panel intelligence-panel"><div class="panel-head"><div><h2>${esc(title)}</h2>${sub?`<p class="small muted">${esc(sub)}</p>`:''}</div></div><div class="panel-body">${body}</div></section>`;
const list=items=>`<ul class="evidence-list">${items.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`;
const time=value=>value?new Date(value).toLocaleString('es-PE',{timeZone:'America/Lima'}):'Pendiente';
const bands=['00:00–05:59','06:00–11:59','12:00–17:59','18:00–23:59'];
const days=['lunes','martes','miércoles','jueves','viernes','sábado','domingo'];
const alertStates={new:'Nueva',acknowledged:'En revisión',resolved:'Resuelta',dismissed:'Descartada',expired:'Vencida'};
const gateNames={real_data:'Datos reales',field_coverage:'Cobertura de campo',minimum_history:'Historia suficiente',minimum_events:'Eventos suficientes',beats_baseline:'Mejora frente a la base',stable_folds:'Estabilidad temporal',interval_coverage:'Cobertura de intervalos',converged:'Convergencia del ajuste',review_history:'Trazabilidad de revisión'};
const purpose=mode=>`<section class="mode-purpose" aria-label="Para qué sirve este modo"><h2>${esc(purposes[mode].question)}</h2><p>${esc(purposes[mode].meaning)}</p><p class="small"><strong>Tu decisión:</strong> ${esc(purposes[mode].example)}</p></section>`;
const reading=(label,text)=>`<div><dt>${esc(label)}</dt><dd>${esc(text)}</dd></div>`;
const kindNames={preventive:'Patrón para prevenir',reactive:'Reporte reciente',anomaly:'Aumento inusual'};

export function attachIntelligence(ui, root) {
  const gate=createRequestGate();let snapshot=null, mode=['preventive','reactive','predictive','plan','quality'].includes(new URLSearchParams(location.search).get('mode'))?new URLSearchParams(location.search).get('mode'):'preventive', other=null, timer=null, horizon="h24";
  const modes=[['preventive','Preventivo · preparar acciones'],['reactive','Reactivo · revisar avisos'],['predictive','Predictivo · estimar reportes'],['plan','Plan de intervención'],['quality','Datos y trazabilidad']];
  function invalidate(){gate.invalidate();snapshot=null;root.innerHTML='<p class="empty" role="status">Actualizando análisis para la selección…</p>';}
  function render(){
    if(!snapshot||!ui.active())return;
    const supportOpen=root.querySelector('#mode-content')?.getAttribute('aria-labelledby')==='mode-'+mode&&root.querySelector('.supporting-analysis')?.open;
    const d=snapshot, profiles=d.analysis.profiles;
    const active=d.alerts.filter(a=>['new','acknowledged'].includes(a.status)&&['reactive','anomaly'].includes(a.kind));
    root.innerHTML=`<div class="intelligence-heading"><div><p class="small muted">Historial analizado: ${shortDate(d.analysis.period.start)} al ${shortDate(d.analysis.period.end)}, días completos. Los avisos incluyen todas las modalidades de la zona.</p></div><button type="button" class="btn secondary sm" id="monitor-refresh" ${d.actor.role==='reviewer'?'disabled':''}>Comprobar avisos nuevos</button></div>
      <div class="intelligence-tabs" role="tablist" aria-label="Modos de análisis">${modes.map(([id,label])=>`<button type="button" role="tab" id="mode-${id}" data-ai-mode="${id}" aria-controls="mode-content" aria-selected="${id===mode}" tabindex="${id===mode?'0':'-1'}">${label}${id==='reactive'?` (${active.length})`:''}</button>`).join('')}</div>
      <div id="mode-content" role="tabpanel" aria-labelledby="mode-${mode}">${mode==='preventive'?preventive(d):mode==='reactive'?reactive(d):mode==='predictive'?predictive(d):mode==='plan'?interventionPlan(d):quality(d)}</div>
      <p class="small muted" id="intelligence-updated" role="status">Sesión ${esc(d.actor.username)} · ${esc({admin:'Administrador',analyst:'Analista',reviewer:'Revisor'}[d.actor.role]||d.actor.role)}. Última comprobación: ${time(d.monitor.last_run)} · cada ${d.monitor.interval_seconds/60} min y al recibir o revisar reportes. ${d.monitor.error?'No se completó el último ciclo.':''}</p>`;
    if(supportOpen&&root.querySelector('.supporting-analysis'))root.querySelector('.supporting-analysis').open=true;
    if(ui.decisionMap){
      const levels={critica:'#a33324',alta:'#b65c22',media:'#a27b24',baja:'#17675a',indeterminada:'#738078'};
      const profiles=d.analysis.comparisons;
      const cells=profiles.map(p=>{const decision=d.decisions?.preventive.find(x=>x.zone===p.name);const pending=d.decisions?.reactive.filter(x=>x.zone===p.name).length||0;
        return {...p,color:mode==='reactive'?(pending?'#b65c22':'#738078'):levels[decision?.priority]||'#17675a',
          label:mode==='reactive'?p.name+': '+pending+' reportes en cola':mode==='predictive'?p.name+': '+(decision?.prediction?.expected??'sin estimación')+' reportes esperados, ensayo si usa datos ficticios':p.name+': prioridad '+(decision?.priority||'indeterminada')};});
      ui.decisionMap.setCells(cells);ui.decisionMap.setLayer('cells');ui.decisionMap.setSelectedZone(ui.filters.zone);
      const label=document.querySelector('#decision-map-label');if(label)label.textContent=mode==='predictive'?'Conteos esperados de 7 días; no probabilidad de delito. Selecciona una celda para su incertidumbre.':mode==='reactive'?'Celdas con reportes en cola de atención. La validación y la atención son estados distintos.':'Prioridad por reglas de demostración; selecciona una celda para ver la evidencia.';
    }
    attachDecisionForms(root,ui,load);
    root.querySelector('[data-prediction-horizon]')?.addEventListener('change',e=>{horizon=e.target.value;render();});
    root.querySelectorAll('[data-ai-mode]').forEach((button,i,buttons)=>{
      button.onclick=()=>{mode=button.dataset.aiMode;history.replaceState({},'',location.pathname+'?'+ui.query()+'&mode='+mode);render();root.querySelector('#mode-'+mode).focus();};
      button.onkeydown=event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const index=event.key==='Home'?0:event.key==='End'?buttons.length-1:(i+(event.key==='ArrowRight'?1:-1)+buttons.length)%buttons.length;buttons[index].click();};
    });
    root.querySelector('#monitor-refresh').onclick=async event=>{event.target.disabled=true;try{await ui.api('/api/admin/monitor/refresh',{});await load();}catch(error){ui.toast(error.message);if(ui.active())event.target.disabled=false;}};
    root.querySelectorAll('[data-select-zone]').forEach(b=>b.onclick=()=>{ui.filters.zone=b.dataset.selectZone;const el=document.querySelector('#filter-zone');if(el){if(![...el.options].some(o=>o.value===ui.filters.zone))el.add(new Option(ui.filters.zone,ui.filters.zone));el.value=ui.filters.zone;el.dispatchEvent(new Event('change'));}});
    root.querySelector('[data-compare-other]')?.addEventListener('change',e=>{other=e.target.value;render();});
    root.querySelectorAll('.alert-update').forEach(form=>form.onsubmit=async event=>{event.preventDefault();const b=form.querySelector('button');b.disabled=true;
      try{await ui.api('/api/admin/alerts/update',{...Object.fromEntries(new FormData(form)),id:Number(form.dataset.id)});await load();}catch(error){ui.toast(error.message);b.disabled=false;}});
    root.querySelector('#train-model')?.addEventListener('click',()=>train());
    root.querySelectorAll('[data-approve-model]').forEach(button=>button.onclick=async()=>{button.disabled=true;try{await ui.api('/api/admin/models/approve',{id:Number(button.dataset.approveModel)});await load();}catch(error){ui.toast(error.message);button.disabled=false;}});
    root.querySelectorAll('[data-export-model]').forEach(button=>button.onclick=()=>{const model=d.models.find(m=>m.id===Number(button.dataset.exportModel));const url=URL.createObjectURL(new Blob([JSON.stringify(model,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=`Majes_modelo_${model.id}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
    root.querySelector('[data-scenario-slider]')?.addEventListener('input',event=>{
      const factor=Number(event.target.value)/100;
      root.querySelector('#scenario-factor').textContent=`${event.target.value} % del volumen proyectado`;
      root.querySelector('#scenario-output').innerHTML=forecastChart(d.forecast.series.map(p=>({...p,expected:p.expected*factor,lower:null,upper:null})))+
        '<p class="small muted">Escenario condicionado a un factor elegido por el usuario; no es una nueva predicción validada ni un efecto causal de una intervención. Se omiten intervalos porque este supuesto no fue calibrado.</p>';
    });
    root.querySelector('#coverage-form')?.addEventListener('submit',async event=>{event.preventDefault();const b=event.target.querySelector('button');b.disabled=true;
      try{await ui.api('/api/admin/coverage',Object.fromEntries(new FormData(event.target)));await load();}catch(error){ui.toast(error.message);b.disabled=false;}});
    root.querySelector('#user-form')?.addEventListener('submit',async event=>{event.preventDefault();const b=event.target.querySelector('button');b.disabled=true;
      try{await ui.api('/api/admin/users',Object.fromEntries(new FormData(event.target)));event.target.reset();ui.toast('Cuenta creada. Puede ingresar con su usuario y rol.');b.disabled=false;}catch(error){ui.toast(error.message);b.disabled=false;}});
    root.querySelector('#load-audit')?.addEventListener('click',async()=>{try{const r=await ui.api('/api/admin/audit');if(ui.active())root.querySelector('#audit-events').innerHTML=dataTable(['Fecha','Actor','Operación','Referencia'],r.events.map(e=>[time(e.created_at),e.actor,e.event,e.target]));}catch(error){ui.toast(error.message);}});
  }
  function preventive(d){
    const profiles=d.analysis.profiles, p=profiles[0];
    const compare=d.analysis.comparisons.find(x=>x.name===other&&x.name!==p?.name)||d.analysis.comparisons.find(x=>x.name!==p?.name);
    return `${preventiveDecisions(d,ui)}
      <details class="supporting-analysis"><summary>Ver gráficos y comparación que respaldan la lectura</summary>
      ${panel('Cómo leer la comparación',`<p>El radar permite comparar dos zonas: cuanto más se extiende una figura hacia un eje, mayor es ese indicador respecto de las demás zonas del filtro. El número 100 representa el máximo observado, no un 100 % de riesgo.</p>${p?`<label class="field"><span>Comparar ${esc(p.name)} con</span><select data-compare-other>${d.analysis.comparisons.filter(x=>x.name!==p.name).map(x=>`<option value="${esc(x.name)}" ${compare?.name===x.name?'selected':''}>${esc(x.name)}</option>`).join('')}</select></label>${radarChart([p,...(compare?[compare]:[])])}`:'<p class="empty">Selecciona una zona con datos.</p>'}`)}
      ${panel('Qué zonas reúnen más gravedad reportada',zoneComparison(d.analysis.comparisons,'harm'),'Las barras ayudan a ordenar la revisión; no estiman la probabilidad de nuevos hechos.')}
      ${panel('Qué se observa en las zonas cercanas',d.analysis.neighbours.length?dataTable(['Zona vecina','Reportes','Similitud semanal','Qué significa'],d.analysis.neighbours.map(n=>[n.zone,n.count,n.correlation??'Historia insuficiente',n.message])):'<p class="empty">Selecciona una zona para explorar vecinas. Solo se compara el patrón temporal cuando hay historia suficiente.</p>')}
      </details>`;
  }
  function reactive(d){
    const p=d.analysis.profiles[0], r=reactiveReading(d.alerts);
    return `${reactiveQueue(d)}${panel(r.title,`<dl class="decision-facts">${reading('Qué significa',r.meaning)}${reading('Qué hacer ahora',r.action)}</dl>
      <p class="reading-evidence">Pendientes: <strong>${r.reports}</strong> avisos por reportes recientes · <strong>${r.anomalies}</strong> aumentos inusuales · <strong>${r.preventive}</strong> avisos de planificación preventiva.</p>
      <p class="small muted">Los avisos preventivos señalan una tarea de planificación; no son una emergencia. El sistema registra revisiones, pero no despacha personal ni presenta denuncias.</p>`)}
    ${panel('Avisos: revisa el motivo y registra tu decisión',d.alerts.length?d.alerts.slice(0,50).map(a=>{
      const pending=['new','acknowledged'].includes(a.status), e=a.evidence;
      const finding=a.kind==='reactive'?`Se recibió el reporte ${e.report_id}${e.provisional?', aún pendiente de validación':''}. Motivo de atención: ${(e.reasons||[]).join('; ')||'requiere revisión de gravedad'}.`:
        a.kind==='anomaly'&&e.recent_24h!==undefined?`Hubo ${e.recent_24h} reportes revisados en 24 horas, frente a ${e.reference_24h_mean} en ventanas históricas comparables.`:a.kind==='anomaly'?`Hubo ${e.recent_7d} reportes en los últimos 7 días completos, frente a una referencia de ${e.reference_7d_mean} por semana. Superó el umbral de revisión de ${e.upper}.`:
        `En ${e.recurrent_weeks} de las últimas 4 semanas hubo al menos 3 reportes. Es un aviso para planificar una revisión preventiva.`;
      const next=a.kind==='reactive'?'Abre el reporte, verifica fecha, ubicación, evidencia y posibles duplicados. Después asigna responsable y guarda la revisión.':
        a.kind==='anomaly'?'Comprueba los registros recientes, los duplicados y si aumentó la participación antes de decidir una respuesta.':'Coordina la propuesta del modo Preventivo y registra quién se hará cargo.';
      return `<article class="alert-card"><div class="row spread"><h3>${esc(a.zone)} · ${esc(kindNames[a.kind]||a.title)}</h3><span class="badge ${a.severity==='alta'?'alta':'media'}">Prioridad de revisión ${esc(a.severity)}</span><span class="badge">${esc(a.status_label)}</span></div>
      <dl class="decision-facts">${reading('Qué activó el aviso',finding)}${reading(pending?'Siguiente paso':'Seguimiento',pending?next:'Este aviso ya no está pendiente. Consulta la nota y el responsable para conocer la decisión registrada.')}</dl>
      <p class="small muted">Primera detección: ${time(a.first_seen)} · última comprobación: ${time(a.last_seen)} · ${a.signal_present?'el motivo sigue presente':'el motivo ya no aparece en la comprobación actual'}.</p>
      <details><summary>Evidencia de la alerta ${a.id}</summary>${dataTable(['Variable','Valor'],Object.entries(a.evidence).map(([k,v])=>[k,typeof v==='object'?JSON.stringify(v):v]))}</details>
      ${a.evidence.report_id?`<a class="text-link" href="/gestion?report=${encodeURIComponent(a.evidence.report_id)}" data-route>Revisar reporte →</a>`:''}
      <form class="alert-update compact-form" data-id="${a.id}"><label class="field"><span>Estado de la revisión</span><select name="status">${a.status==='expired'?'<option value="expired" selected disabled>Vencida · elige un estado</option>':''}${Object.entries(alertStates).filter(([k])=>k!=='expired').map(([key,label])=>`<option value="${key}" ${key===a.status?'selected':''}>${label}</option>`).join('')}</select></label><label class="field"><span>Quién se hará cargo</span><input name="assignee" maxlength="120" value="${esc(a.assignee)}"></label><label class="field"><span>Qué se comprobó o qué se hizo</span><input name="note" required minlength="6" maxlength="600" value="${esc(a.note)}"></label><button class="btn secondary sm" ${d.actor.role==='analyst'?'disabled':''}>Guardar revisión</button></form><p class="small muted">En revisión: alguien lo está verificando. Resuelta: la revisión se atendió y quedó documentada. Descartada: se documentó por qué no requiere atención.</p></article>`;
      }).join(''):'<p class="empty">Todavía no hay avisos registrados para esta zona. Los nuevos reportes se comprueban al recibirse y cada cinco minutos.</p>','Primero aparecen los pendientes. Una prioridad alta indica revisar antes; no confirma que exista una emergencia.')}
      <details class="supporting-analysis"><summary>Ver la comparación histórica y el recuento de estados</summary>
      ${panel(p?`¿Hubo más reportes de lo habitual en ${p.name}?`:'¿Hubo más reportes de lo habitual?',p?`<p>${p.history_sufficient?(p.anomaly?`Sí: los ${p.recent} reportes de los últimos 7 días completos superaron el nivel de revisión (${p.upper}). Primero hay que comprobar la causa del aumento.`:`No se superó el nivel de revisión: hubo ${p.recent} reportes; el nivel para señalar un aumento es mayor que ${p.upper}.`):'No se puede concluir si hubo un aumento inusual: falta historia o constancia de captación suficientes.'}</p><p>La referencia de las cuatro semanas anteriores es de ${p.baseline} reportes por semana.</p>${signalChart(p)}<p class="small muted">La semana 8 es el último bloque de 7 días completos. La línea verde muestra conteos; la discontinua muestra el promedio de las cuatro semanas anteriores a cada punto. El umbral es una regla exploratoria, no una prueba de riesgo.</p>`:'<p class="empty">Falta historia para comparar cambios.</p>')}
      ${panel('Estados registrados',dataTable(['Estado','Cantidad'],Object.entries(alertStates).map(([key,label])=>[label,d.alerts.filter(a=>a.status===key).length])))}
      </details>`;
  }
  function predictive(d){
    const latest=d.models[0], f=d.forecast, forecastModel=d.models.find(m=>m.id===f.model_id)||latest;
    const r=predictiveReading(f,forecastModel,ui.filters.zone);
    return `${panel('Estimaciones y planificación',`${horizonResult(d,horizon)}
      <button class="btn" id="train-model" ${d.actor.role==='reviewer'?'disabled':''}>${latest?'Volver a calcular y comprobar la estimación':'Calcular y comprobar la estimación'}</button><p id="training-progress" class="small" role="status"></p>
      `)}
      ${f.available?panel('Cómo leer la estimación diaria',`<p>La línea verde es la estimación seleccionada tras comparar el error histórico. La línea discontinua es la referencia sencilla para compararlo.${f.series.every(p=>Number.isFinite(p.lower)&&Number.isFinite(p.upper))?' La franja sombreada muestra el rango de incertidumbre por día; cuanto más ancha, menos precisa es la estimación.':''}</p><div class="chart-legend"><span>● Estimación del modelo</span><span>┄ Referencia sencilla</span></div>${forecastChart(f.series)}<p class="small muted">${esc(f.interval_note)} Datos hasta ${time(f.input_cutoff)}. Modelo #${f.model_id}; ejecución #${f.prediction_id}.</p>
        <details><summary>Explorar qué pasaría si se registraran más o menos reportes</summary><label class="field"><span id="scenario-factor">100 % del volumen proyectado</span><input data-scenario-slider type="range" min="50" max="150" step="10" value="100"></label><p class="small muted">Este control solo multiplica el conteo por un factor elegido por ti. Más participación puede aumentar los reportes sin que haya más hechos. No simula el efecto de un patrullaje.</p><div id="scenario-output"></div></details>`):''}
      <details class="supporting-analysis"><summary>Ver evaluación técnica, controles y versiones</summary>
      ${latest?panel('¿El último modelo fue mejor que la referencia?',`<p>Se probaron periodos históricos cuyo resultado ya conocemos. Se midió cuánto se alejaba la estimación del conteo observado. Un error menor es mejor.</p><div class="model-score-grid"><div><span>Error medio del modelo · reportes por zona y día</span><strong>${latest.evaluation.model.mae}</strong></div><div><span>Error medio de la referencia sencilla</span><strong>${latest.evaluation.baseline.mae}</strong></div><div><span>Días y zonas cuyo conteo quedó dentro del rango</span><strong>${latest.evaluation.interval_coverage_percent}%</strong></div></div>
      <p>${latest.evaluation.improvement_percent>0?`El modelo redujo el error medio en ${latest.evaluation.improvement_percent} %. Falta comprobar los demás controles; mejorar el error no basta para aprobarlo.`:'El modelo no mejoró el error de la referencia sencilla. No se recomienda aprobarlo para uso operativo.'}</p>
      <details><summary>Evaluación temporal y geográfica</summary>${dataTable(['Entrenado hasta','Evaluación desde','Hasta','MAE modelo','MAE base'],latest.evaluation.folds.map(f=>[f.train_end,f.test_start,f.test_end,f.model.mae,f.baseline.mae]))}
      ${latest.evaluation.geographic?`<p>Zona reservada ${esc(latest.evaluation.geographic.zone)}: MAE ${latest.evaluation.geographic.metrics.mae}. ${esc(latest.evaluation.geographic.meaning)}</p>`:''}</details>
      <details><summary>Criterios de aprobación</summary>${dataTable(['Criterio','Resultado'],Object.entries(latest.gates).map(([k,v])=>[gateNames[k]||k,v?'Cumplido':'Pendiente']))}</details>
      ${latest.evaluation.comparisons?dataTable(['Comparador','MAE','RMSE'],Object.entries(latest.evaluation.comparisons).map(([k,v])=>[{nb:'NB2 con dispersión de entrenamiento',no_neighbours:'Sin historia de vecinas',no_calendar:'Sin calendario semanal'}[k]||k,v.mae,v.rmse])):''}${latest.evaluation.probability?dataTable(['Error Brier','Brier referencia','Amplitud media intervalo'],[[latest.evaluation.probability.brier,latest.evaluation.probability.baseline_brier,latest.evaluation.mean_interval_width]]):''}${list(latest.limitations)}<div class="row"><button class="btn secondary sm" data-export-model="${latest.id}">Exportar artefacto y evaluación</button>${d.actor.role==='admin'?`<button class="btn secondary sm" data-approve-model="${latest.id}" ${latest.eligible?'':'disabled'}>Aprobar uso operativo</button>`:''}</div>
      <p class="small muted">Versión ${esc(latest.version)} · modelo #${latest.id} · ${time(latest.trained_at)} · huella ${esc(latest.data_hash.slice(0,16))}.</p>`):''}
      ${d.models.length?panel('Versiones de modelos',dataTable(['ID','Estado','Entrenado','Error medio','Error de referencia'],d.models.slice(0,15).map(m=>[m.id,m.status,time(m.trained_at),m.evaluation.model.mae,m.evaluation.baseline.mae]))):'<p class="empty">Aún no hay evaluaciones. Primero calcula y comprueba una estimación.</p>'}</details>`;
  }
  function quality(d){
    const q=d.quality;
    return `${panel('Calidad y representatividad',`<p>${q.total} registros en el historial filtrado; ${q.synthetic} sintéticos. ${q.duplicate_pairs} parejas candidatas a duplicado y ${q.confirmed_duplicates} duplicados confirmados.</p>
      ${dataTable(['Campo','Faltantes o no indicados'],q.missing.map(m=>[m.field,m.count]))}
      ${dataTable(['Control','Resultado'],[['Coordenadas fuera del área',q.outside_area],['Con precisión GPS',q.gps_with_accuracy],['Fechas o demoras negativas',q.future_or_negative_delay],['Demora mediana de reporte · horas',q.median_reporting_delay_hours]])}
      ${list(q.limitations)}<details><summary>Distribución temporal y estados</summary>${dataTable(['Mes','Reportes'],q.monthly.map(m=>[m.month,m.count]))}${dataTable(['Estado','Reportes'],Object.entries(q.statuses))}</details>`)}
      ${panel('Cobertura de captación',dataTable(['Zona','Desde','Hasta','Procedencia','Registrado por'],d.coverage.slice(-30).map(c=>[c.zone,c.start_date,c.end_date,c.source,c.actor]))+
        (d.actor.role==='admin'?`<details><summary>Registrar un intervalo verificado</summary><p>Declarar cobertura no convierte reportes ficticios en datos reales. Documenta cómo se comprobó la captación.</p>
        <form id="coverage-form" class="compact-form"><label class="field"><span>Zona</span><input name="zone" required value="${esc(ui.filters.zone)}"></label><label class="field"><span>Desde</span><input type="date" name="start_date" required value="${d.analysis.period.start}"></label><label class="field"><span>Hasta</span><input type="date" name="end_date" required value="${d.analysis.period.end}"></label><label class="field"><span>Procedencia</span><select name="source"><option value="demo">Demostración</option><option value="field">Campo verificado</option></select></label><label class="field"><span>Cómo se verificó</span><textarea name="note" required minlength="12" maxlength="600"></textarea></label><button class="btn secondary">Registrar cobertura</button></form></details>`:''))}
      ${panel('Trazabilidad de decisiones',`<p>Cada revisión, alerta atendida, acción y entrenamiento conserva actor y fecha. La huella de datos permite identificar cambios en el conjunto analizado.</p><p class="small">Huella actual: ${esc(d.data_hash.slice(0,24))}.</p><button class="btn secondary sm" id="load-audit">Consultar últimas operaciones</button><div id="audit-events"></div>${d.actor.role==='admin'?'<p><a href="/api/admin/backup" class="btn secondary sm">Descargar respaldo privado</a></p><p class="small muted">Incluye reportes, evidencias y configuración de cuentas. Guárdalo en almacenamiento protegido.</p>':''}`)}
      ${d.actor.role==='admin'?panel('Cuentas y roles',`<details><summary>Crear una cuenta individual</summary><form id="user-form" class="compact-form"><label class="field"><span>Usuario</span><input name="username" required minlength="3" maxlength="40" autocomplete="off"></label><label class="field"><span>Contraseña</span><input name="password" type="password" required minlength="12" maxlength="200" autocomplete="new-password"></label><label class="field"><span>Rol</span><select name="role"><option value="analyst">Analista: análisis y acciones</option><option value="reviewer">Revisor: validación y alertas</option><option value="admin">Administrador</option></select></label><button class="btn secondary">Crear cuenta</button></form></details>`):''}`;
  }
  async function train(){
    const b=root.querySelector('#train-model');b.disabled=true;
    try{
      const job=await ui.api('/api/admin/models/train',{...ui.filters});
      const poll=async()=>{
        if(!ui.active())return;
        const result=await ui.api('/api/admin/training-job?id='+encodeURIComponent(job.id));
        const output=root.querySelector('#training-progress');
        if(result.status==='running'){if(output)output.textContent=result.progress||'Calculando y comprobando con datos históricos…';setTimeout(()=>poll().catch(e=>ui.toast(e.message)),1000);}
        else if(result.status==='completed'){ui.toast('Cálculo terminado. Revisa si la estimación se puede utilizar.');await load();}
        else {if(output)output.textContent=result.error;const current=root.querySelector('#train-model');if(current)current.disabled=false;}
      };
      await poll();
    }catch(error){ui.toast(error.message);if(ui.active())b.disabled=false;}
  }
  async function load(automatic=false){
    if(!ui.active())return;
    if(automatic&&root.contains(document.activeElement)&&['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName))return;
    const token=gate.begin(ui.filters);
    try{const d=await ui.api('/api/admin/intelligence?'+ui.query());if(!ui.active()||!gate.accepts(token,ui.filters))return;snapshot=d;render();}
    catch(error){if(ui.active()&&gate.accepts(token,ui.filters))root.innerHTML=`<p class="error" role="alert">${esc(error.message)}</p>`;}
  }
  timer=setInterval(()=>{if(!ui.active()){clearInterval(timer);return;}load(true);},60000);
  return {load,invalidate};
}
