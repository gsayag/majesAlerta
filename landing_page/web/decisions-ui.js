import {escapeHtml as esc,dataTable,priorityDial} from './charts.js';
const priorities={critica:'Crítica',alta:'Alta',media:'Media',baja:'Baja',indeterminada:'Indeterminada'};
const states={unknown:'Atención no documentada',pending:'Pendiente',attending:'En atención',closed:'Atención cerrada'};
const field=(label,text)=>`<div><dt>${esc(label)}</dt><dd>${esc(text)}</dd></div>`;
const panel=(title,body)=>`<section class="panel intelligence-panel"><div class="panel-head"><h2>${esc(title)}</h2></div><div class="panel-body">${body}</div></section>`;
// Fechas y antigüedad legibles: "2 nov., 02:58 a. m." y "hace 3 h" o "hace 29 días".
export const readableDate=value=>{const d=new Date(value);return Number.isNaN(d.getTime())?String(value??''):d.toLocaleString('es-PE',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',timeZone:'America/Lima'});};
export const readableAge=hours=>{if(hours===null||hours===undefined||hours==='')return 'sin dato';const h=Number(hours);if(!Number.isFinite(h)||h<0)return 'sin dato';if(h<1)return 'hace menos de 1 h';if(h<48)return `hace ${Math.round(h)} h`;return `hace ${Math.round(h/24)} días`;};
const when=w=>`${w.day}, ${w.start}–${w.end}${w.next_day?' del día siguiente':''}`;

export function preventiveDecisions(d,ui){
 const proposals=d.decisions?.preventive||[];
 return panel('Intervenciones propuestas por celda',proposals.length?proposals.slice(0,5).map(p=>{
  const existing=d.actions.find(a=>a.proposal_key===p.key);
  return `<article class="preventive-zone decision-reading"><div class="row spread"><h3>${esc(p.zone)} · ${esc(p.problem)}</h3>${priorityDial(p.priority)}</div>
   <p class="reading-evidence">${esc(p.reasons.join(' '))} ${p.evidence.reports} reportes revisados de esta modalidad del ${esc(p.evidence.period.start)} al ${esc(p.evidence.period.end)}.</p>
   <dl class="decision-facts">${field('Acción propuesta',p.action)}${field('Días y horario observados',p.windows.length?p.windows.map(when).join('; '):'Sin patrón conjunto suficiente; validar horario con el responsable.')}
   ${field('Momento propuesto para intervenir',p.windows.length?p.windows.map(w=>`${w.day}: ${w.intervention_start}${w.preparation_previous_day?' del día anterior':''}–${w.intervention_end}${w.next_day?' del día siguiente':''}; preparación configurable de ${w.preparation_minutes} minutos`).join('; '):'Después de completar la inspección y acordar recursos.')}
   ${field('Área y recursos sugeridos',p.suggested_area+'. '+p.resources+'. No hay disponibilidad confirmada ni tiempo estimado de llegada.')}
   ${field('Seguimiento',p.follow_up)}</dl>
   ${p.prediction?`<p class="small">Predicción #${p.prediction.id}: ${p.prediction.expected} reportes esperados para ${esc(p.prediction.start)}–${esc(p.prediction.end)}. ${p.prediction.experimental?'Experimento: no modifica la prioridad operativa.':'Modelo aprobado considerado por la política.'}</p>`:''}
   <details><summary>Ver evidencia y límites</summary>${dataTable(['Día inicial','Intervalo observado','Reportes','Semanas distintas'],p.windows.map(w=>[w.day,w.start+'–'+w.end,w.count,w.distinct_weeks]))}<p>${esc(p.confidence)}. ${esc(p.policy_status)}.</p><p>${esc(p.target_outcome)}</p><p>Sin intervención: ${esc(p.if_unattended)}</p><p>${esc(p.limitations.join(' '))}</p></details>
   ${existing?`<p class="action-saved">Propuesta #${existing.id} registrada: ${esc(existing.status)}. <a href="/acciones" data-route>Ver seguimiento →</a></p>`:`<details class="action-proposal"><summary>Registrar propuesta para evaluación</summary><form class="proposal-form compact-form" data-key="${esc(p.key)}" data-zone="${esc(p.zone)}"><label class="field"><span>Responsable con quien se coordinará</span><input name="responsible" required minlength="2" maxlength="120" value="${esc(p.suggested_area)}"></label><label class="field"><span>Inicio propuesto</span><input type="date" name="start_date" required value="${d.generated_at.slice(0,10)}"></label><button class="btn secondary" ${d.actor.role==='reviewer'?'disabled':''}>Enviar a evaluación</button></form></details>`}
  </article>`;
 }).join(''):'<p class="empty">No hay historia revisada en esta selección. Completa la información antes de proponer una intervención.</p>');
}

export function reactiveQueue(d){
 const r=d.decisions?.reactive||[],counts=d.decisions?.attention_counts||{};
 return panel('Atención pendiente y orden de revisión',`<div class="attention-counts">${Object.entries(states).map(([k,v])=>`<span>${v}: <strong>${counts[k]||0}</strong></span>`).join('')}</div>
  ${r.length?r.slice(0,25).map((p,i)=>`<article class="alert-card" data-queue-item ${i>=8?'hidden':''}><div class="row spread"><h3>${esc(p.zone)} · ${esc(p.report_id)}</h3><span class="badge ${['critica','alta'].includes(p.priority)?'alta':''}">${esc(priorities[p.priority])}</span><span class="badge">${esc(states[p.attention_status])}</span></div>
  <p>${esc(p.action)}</p><p><strong>Inicio recomendado:</strong> ${esc(p.response_time)} · ${esc(p.suggested_area)}.</p>
  <p class="small">Hecho: ${esc(readableDate(p.occurred_at))} · recibido ${readableAge(p.age_hours)} · verificación: ${esc(p.verification)}. ${p.overdue?'Plazo registrado vencido.':''}</p>
  ${p.reasons.length?`<p class="small">Motivos: ${esc(p.reasons.join('; '))}</p>`:''}
  ${p.possible_duplicates.length?`<p class="reading-evidence">Posibles duplicados: ${esc(p.possible_duplicates.join(', '))}. Comprueba si corresponden al mismo hecho; no se fusionan automáticamente.</p>`:''}
  ${p.possible_recurrence.length?`<p class="small">Antecedentes: ${esc(p.possible_recurrence.join(', '))}. ${esc(p.recurrence_meaning)}</p>`:''}
  <a href="/gestion?report=${encodeURIComponent(p.report_id)}" class="text-link" data-route>Verificar reporte y evidencia →</a>
  <details><summary>Registrar atención</summary><form class="attention-form compact-form" data-id="${esc(p.report_id)}"><label class="field"><span>Estado de atención</span><select name="status"><option value="pending">Pendiente</option><option value="attending">En atención</option><option value="closed">Atención cerrada</option></select></label><label class="field"><span>Responsable asignado</span><input name="assigned_area" required maxlength="120" placeholder="Nombre o equipo confirmado"></label><label class="field"><span>Plazo acordado · no es llegada estimada</span><input name="due_at" type="datetime-local"></label><label class="field"><span>Qué se verificó o realizó</span><input name="note" required minlength="6" maxlength="600"></label><button class="btn secondary" ${d.actor.role==='analyst'?'disabled':''}>Guardar atención</button></form></details></article>`).join(''):'<p class="empty">No hay reportes pendientes dentro del alcance de la cola. Esto no demuestra ausencia de hechos.</p>'}
  ${r.length>8?'<button class="btn secondary" data-queue-more>Mostrar más pendientes</button>':''}`)
  +panel('Cambios en las últimas 24 horas',dataTable(['Celda','Revisados · 24 h','Referencia comparable','Resultado'],(d.decisions?.recent_changes||[]).map(c=>[c.zone,c.recent_24h,c.reference_24h_mean,c.sufficient?(c.anomaly?'Aumento por verificar':'Sin superar el umbral'):'Historia insuficiente'])));
}

export function interventionPlan(d){
 const p=d.decisions?.preventive||[];
 return panel('Plan de intervención sugerido',`${dataTable(['Celda','Problema / acción','Horario observado','Prioridad','Área sugerida','Estado'],p.map(x=>[x.zone,x.action,x.windows.map(when).join('; ')||'Por validar',priorities[x.priority],x.suggested_area,d.actions.find(a=>a.proposal_key===x.key)?.status||'Sin registrar']))}
  <p><a href="/acciones" data-route class="text-link">Evaluar propuestas y documentar ejecución →</a></p>`)
  +panel('Agenda de intervenciones registradas',dataTable(['ID','Celda','Inicio propuesto','Fin propuesto','Responsable','Estado','Inicio real'],d.actions.filter(a=>d.analysis.profiles.some(p=>p.name===a.zone)).slice(0,50).map(a=>[a.id,a.zone,a.start_date,a.end_date,a.responsible,a.status,a.actual_started_at||'Sin ejecución documentada'])))
  +panel('Historial de decisiones',dataTable(['Fecha','Actor','Tipo','Referencia','Operación'],(d.decision_history||[]).map(e=>[e.created_at,e.actor,e.kind,e.target,e.event])));
}

export function horizonResult(d,horizon='h24'){
 const f=d.forecast,model=d.models.find(m=>m.id===f.model_id)||d.models[0];
 const controls=`<label class="field"><span>Horizonte de predicción</span><select data-prediction-horizon>${[['h3','Próximas 3 horas'],['h6','Próximas 6 horas'],['h12','Próximas 12 horas'],['h24','Próximas 24 horas'],['d1','Mañana'],['d3','Próximos 3 días completos'],['d7','Próximos 7 días completos']].map(([k,v])=>`<option value="${k}" ${k===horizon?'selected':''}>${v}</option>`).join('')}<option disabled>30 días · pendiente de evaluación</option></select></label>`;
 if(!f.available)return controls+`<p class="empty">${esc(f.reason)}</p>`;
 const method=`<p><strong>Método utilizado:</strong> ${esc(horizon.startsWith('h')?'Gamma-Poisson por celda, día y hora':f.selected_method||'Poisson')}. ${horizon.startsWith('h')?'':esc(f.selection_reason||'')}</p>`;
 const experimental=f.experimental?'<p class="reading-evidence"><strong>Ensayo con datos ficticios.</strong> No habilitado para decisiones operativas.</p>':'';
 if(horizon.startsWith('h')){
  const w=f.window_forecast;
  if(!w?.available)return controls+experimental+method+`<p>${esc(w?.reason||'Vuelve a entrenar para evaluar ventanas horarias.')}</p>`;
  const value=w.series.find(p=>p.horizon_hours===Number(horizon.slice(1)));
  return controls+experimental+method+`<div id="prediction-reading">${value.available?`<h3>${(value.probability_any*100).toFixed(1)} % de al menos un reporte revisado</h3><p>${esc(value.zone)} · ${esc(value.start)} a ${esc(value.end)}. Conteo esperado: ${value.expected.toFixed(2)}; rango aproximado ${value.lower}–${value.upper}.</p><p>${esc(value.target)} El porcentaje es una estimación del modelo, no precisión ni probabilidad de todos los delitos.</p>`:`<p class="empty">${esc(value.reason)}</p>`}
   <p><strong>Planificación:</strong> ${value.available?'Usar junto con la propuesta preventiva.':'Mantener seguimiento y recopilar más casos comparables antes de utilizar este horizonte.'}</p>
   <details><summary>Evaluación de esta ventana</summary>${dataTable(['Ventanas evaluadas','Positivas','Error medio','Error referencia','Brier modelo','Brier referencia','Cobertura / amplitud'],[[value.evaluation.n,value.evaluation.positive,value.evaluation.mae,value.evaluation.baseline_mae,value.evaluation.brier,value.evaluation.baseline_brier,value.evaluation.coverage_percent+' % / '+value.evaluation.mean_width]])}<p>Un Brier menor es mejor. La cobertura corresponde a un intervalo nominal del 80 %. ${esc(w.limitations.join(' '))}</p></details></div>`;
 }
 const n=Number(horizon.slice(1)),series=f.series.slice(0,n),sum=series.reduce((a,p)=>a+p.expected,0);
 const quality=model?.evaluation.probability;
 return controls+experimental+method+`<div id="prediction-reading"><h3>${sum.toFixed(2)} reportes revisados esperados</h3><p>Del ${esc(series[0].date)} al ${esc(series.at(-1).date)}. Es un promedio, no una cantidad garantizada. No se suman los intervalos diarios como si fueran un intervalo conjunto.</p>
 <p><strong>Planificación:</strong> ${f.experimental?'Experimental: requiere datos reales para decidir recursos.':'Contrastar el volumen con la capacidad de revisión y los responsables.'}</p>
 ${model?.evaluation.improvement_percent<=0?'<p>El modelo no mejoró el error medio de la referencia sencilla; no se recomienda aprobarlo.</p>':''}
 ${dataTable(['Fecha','Conteo esperado','Referencia','Intervalo diario','Probabilidad de al menos un reporte'],series.map(p=>[p.date,p.expected,p.baseline,p.lower==null?'Sin intervalo agregado':p.lower+'–'+p.upper,quality&&quality.brier<quality.baseline_brier&&quality.positive_windows>=30&&Number.isFinite(p.probability_any)?(p.probability_any*100).toFixed(1)+' % · experimental si usa datos ficticios':'Sin validación suficiente']))}</div>`;
}

export function attachDecisionForms(root,ui,reload){
 root.querySelector('[data-queue-more]')?.addEventListener('click',event=>{root.querySelectorAll('[data-queue-item]').forEach(el=>el.hidden=false);event.target.hidden=true;});
 for(const form of root.querySelectorAll('.proposal-form,.attention-form'))form.onsubmit=async event=>{
  event.preventDefault();const button=form.querySelector('button');button.disabled=true;
  try{
   const proposal=form.classList.contains('proposal-form');
   await ui.api(proposal?'/api/admin/proposals':'/api/admin/attention',{
    ...ui.filters,...Object.fromEntries(new FormData(form)),...(proposal?{key:form.dataset.key,zone:form.dataset.zone}:{id:form.dataset.id})});
   ui.toast(proposal?'Propuesta registrada, pendiente de evaluación.':'Atención documentada.');await reload();
  }catch(error){ui.toast(error.message);button.disabled=false;}
 };
}
