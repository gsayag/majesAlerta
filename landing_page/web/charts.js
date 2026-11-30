// SVG locales y tablas equivalentes: no requieren servicios ni librerías nuevas.
export const escapeHtml = value => String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const safeNumber = n => Number.isFinite(n)?n:0;
export const dataTable = (heads, rows) => `<div class="table-scroll"><table><thead><tr>${heads.map(h=>`<th scope="col">${escapeHtml(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${escapeHtml(v??'Reservado')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;

export function priorityDial(priority){
  const levels=['baja','media','alta','critica'],labels=['Baja','Media','Alta','Crítica'];
  const selected=levels.indexOf(priority),label=labels[selected]||'Sin determinar';
  return `<figure class="priority-dial"><svg viewBox="0 0 180 110" role="img" aria-label="Prioridad ordinal ${label}. Regla de demostración; no es probabilidad.">${levels.map((_,i)=>{const a=Math.PI+i*Math.PI/4+.04,b=Math.PI+(i+1)*Math.PI/4-.04;return `<path d="M${90+65*Math.cos(a)},${80+65*Math.sin(a)} A65,65 0 0,1 ${90+65*Math.cos(b)},${80+65*Math.sin(b)}" fill="none" stroke="${selected===i?['#17675a','#a27b24','#b65c22','#a33324'][i]:'#dce5dc'}" stroke-width="13"/>`;}).join('')}<text x="90" y="82" text-anchor="middle" font-size="14" fill="#153e38">${label}</text><text x="90" y="104" text-anchor="middle" font-size="10">Prioridad · sin porcentaje</text></svg></figure>`;
}

export function radialClock(counts) {
  const values=Array.from({length:24},(_,i)=>Math.max(0,safeNumber(counts[i]))), max=Math.max(1,...values), sum=values.reduce((a,b)=>a+b,0);
  const point=(hour,r)=>[180+Math.sin(hour*Math.PI/12)*r,160-Math.cos(hour*Math.PI/12)*r];
  return `<figure class="radial-figure"><svg viewBox="0 0 360 320" role="img" aria-label="Perfil horario radial: ${sum} reportes. Longitudes proporcionales al conteo. Tabla disponible debajo.">
  ${[45,80,115].map(r=>`<circle cx="180" cy="160" r="${r}" fill="none" stroke="#dbe3d6"/>`).join('')}
  ${values.map((v,h)=>{const a=point(h,45),b=point(h,45+70*v/max),label=point(h,136);return `<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="${v===max?'#a96722':'#17675a'}" stroke-width="7"><title>${String(h).padStart(2,'0')}:00: ${v} reportes</title></line>${h%3===0?`<text x="${label[0]}" y="${label[1]+4}" text-anchor="middle" font-size="13">${String(h).padStart(2,'0')} h</text>`:''}`;}).join('')}
  <text x="180" y="155" text-anchor="middle" font-size="21" fill="#153e38">${sum}</text><text x="180" y="177" text-anchor="middle" font-size="12">reportes</text></svg>
  <figcaption>La longitud representa cantidad por hora del hecho. No indica probabilidad ni gravedad.</figcaption></figure>
  <details><summary>Ver conteos por hora</summary>${dataTable(['Hora · Perú','Reportes'],values.map((n,h)=>[`${String(h).padStart(2,'0')}:00`,n]))}</details>`;
}

export function radarChart(profiles) {
  if(!profiles.length)return '<p class="empty">No hay zonas con datos para construir un perfil.</p>';
  const colors=['#17675a','#a96722'], labels=profiles[0].radar.labels;
  const point=(i,r)=>[200+Math.sin(i*Math.PI*2/labels.length)*r,155-Math.cos(i*Math.PI*2/labels.length)*r];
  const polygon=radius=>labels.map((_,i)=>point(i,radius).join(',')).join(' ');
  return `<svg class="radar-chart" viewBox="0 0 400 310" role="img" aria-label="Perfil relativo entre zonas. Porcentaje del máximo del filtro; no es riesgo calibrado.">
  ${[25,50,75,100].map(r=>`<polygon points="${polygon(r)}" fill="none" stroke="#dbe3d6"/><text x="205" y="${155-r}" font-size="10" fill="#52675b">${r}</text>`).join('')}
  ${labels.map((label,i)=>{const p=point(i,130),end=point(i,100);return `<line x1="200" y1="155" x2="${end[0]}" y2="${end[1]}" stroke="#dbe3d6"/><text x="${p[0]}" y="${p[1]+4}" text-anchor="middle" font-size="13">${escapeHtml(label)}</text>`;}).join('')}
  ${profiles.slice(0,2).map((p,i)=>`<polygon points="${p.radar.values.map((v,j)=>point(j,Math.max(0,Math.min(100,v))).join(',')).join(' ')}" fill="${colors[i]}" fill-opacity=".14" stroke="${colors[i]}" stroke-width="2"/>`).join('')}</svg>
  <div class="chart-legend">${profiles.slice(0,2).map((p,i)=>`<span style="color:${colors[i]}">● ${escapeHtml(p.name)}</span>`).join('')}</div>
  <p class="small muted">Cada eje usa el máximo del mismo conjunto como 100. Recurrencia: semanas con al menos 3 reportes en las últimas 4 semanas completas. Este perfil no es una probabilidad ni un índice validado.</p>
  ${dataTable(['Variable',...profiles.slice(0,2).map(p=>p.name),'Máximo de referencia'],labels.map((label,i)=>[label,...profiles.slice(0,2).map(p=>p.radar.raw[i]),profiles[0].radar.maxima[i]]))}`;
}

export function zoneComparison(items, metric='count') {
  const visible=items.slice(0,12), max=Math.max(1,...visible.map(p=>safeNumber(p[metric])));
  const names={count:'Reportes',harm:'Índice de daño',recurrent_weeks:'Semanas recurrentes'};
  return `<div class="comparison-bars" aria-label="Comparación de zonas por ${names[metric]||'valor'}">${visible.map(p=>`<button type="button" class="comparison-row" data-select-zone="${escapeHtml(p.name)}"><span>${escapeHtml(p.name)}</span><span class="comparison-track"><span style="width:${p[metric]/max*100}%"></span></span><strong>${p[metric]}</strong></button>`).join('')}</div>
  ${dataTable(['Zona','Reportes','Periodo anterior','Daño','Semanas recurrentes'],visible.map(p=>[p.name,p.count,p.previous,p.harm,p.recurrent_weeks]))}`;
}

export function forecastChart(series, observed=false) {
  if(!series?.length)return '<p class="empty">No hay una proyección disponible para esta selección.</p>';
  const left=48,right=680,top=22,bottom=220,max=Math.max(1,...series.flatMap(p=>[safeNumber(p.expected),safeNumber(p.upper),safeNumber(p.baseline)]));
  const xy=(p,i,key)=>[left+i*(right-left)/Math.max(1,series.length-1),bottom-(bottom-top)*safeNumber(p[key])/max];
  const line=key=>series.map((p,i)=>Number.isFinite(p[key])?xy(p,i,key).join(','):null).filter(Boolean).join(' ');
  const hasBand=series.every(p=>Number.isFinite(p.lower)&&Number.isFinite(p.upper));
  return `<svg class="forecast-chart" viewBox="0 0 720 270" role="img" aria-label="${observed?'Historia semanal observada.':'Proyección de conteos de reportes.'} ${hasBand?'Banda aproximada de predicción al 80 por ciento.':'Sin intervalo representado.'} Tabla debajo.">
  ${[0,.5,1].map(t=>`<line x1="${left}" y1="${bottom-t*(bottom-top)}" x2="${right}" y2="${bottom-t*(bottom-top)}" stroke="#dbe3d6"/><text x="6" y="${bottom-t*(bottom-top)+5}" font-size="13">${(t*max).toFixed(1)}</text>`).join('')}
  ${hasBand?`<polygon points="${line('upper')} ${series.map((p,i)=>xy(p,i,'lower').join(',')).reverse().join(' ')}" fill="#17675a" fill-opacity=".15"/>`:''}
  <polyline points="${line('expected')}" fill="none" stroke="#17675a" stroke-width="3"/>
  ${series.some(p=>Number.isFinite(p.baseline))?`<polyline points="${line('baseline')}" fill="none" stroke="#a96722" stroke-width="2" stroke-dasharray="6 5"/>`:''}
  ${series.map((p,i)=>{const at=xy(p,i,'expected');return `<circle cx="${at[0]}" cy="${at[1]}" r="4" fill="#17675a"><title>${escapeHtml(p.date)}: ${p.expected}; intervalo ${p.lower??'no disponible'}–${p.upper??'no disponible'}</title></circle>`;}).join('')}
  <text x="${left}" y="255" font-size="13">${escapeHtml(series[0].date)}</text><text x="${right}" y="255" text-anchor="end" font-size="13">${escapeHtml(series.at(-1).date)}</text></svg>
  ${dataTable(['Fecha',observed?'Reportes observados':'Conteo esperado','Límite inferior','Límite superior','Línea base'],series.map(p=>[p.date,Number(p.expected).toFixed(2),p.lower??'—',p.upper??'—',p.baseline===undefined?'—':Number(p.baseline).toFixed(2)]))}`;
}

export function signalChart(profile) {
  const series=profile.weeks.map((count,i)=>({date:`Semana ${i+1}`,expected:count,lower:null,upper:null,
    baseline:i>=4?profile.weeks.slice(i-4,i).reduce((a,b)=>a+b,0)/4:undefined}));
  return forecastChart(series,true);
}

export function workflowDiagram(){
  const nodes=[['Captura móvil',10,20],['Validación humana',250,20],['Datos y cobertura',490,20],
    ['Patrones preventivos',10,120],['Cambios y alertas',250,120],['Modelo evaluado',490,120],
    ['Explicación con evidencia',10,220],['Decisión humana',250,220],['Acción y seguimiento',490,220]];
  return `<svg viewBox="0 0 720 300" class="workflow-diagram" role="img" aria-label="Captura, validación y cobertura alimentan análisis preventivo, detección de cambios y modelos evaluados; sus resultados se explican para decisiones humanas y seguimiento.">
    <defs><marker id="flow-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8" fill="#17675a"/></marker></defs>
    ${[[220,45,247,45],[460,45,487,45],[600,70,600,117],[360,70,360,117],[120,70,120,117],[120,170,120,217],[360,170,360,217],[600,170,600,217],[220,245,247,245],[460,245,487,245]].map(([x,y,a,b])=>`<line x1="${x}" y1="${y}" x2="${a}" y2="${b}" stroke="#17675a" stroke-width="2" marker-end="url(#flow-arrow)"/>`).join('')}
    ${nodes.map(([label,x,y])=>`<rect x="${x}" y="${y}" width="210" height="50" rx="8" fill="#edf2e4" stroke="#aabca9"/><text x="${x+105}" y="${y+30}" text-anchor="middle" font-size="14" fill="#153e38">${label}</text>`).join('')}</svg>
    <p class="small muted">El modelo de lenguaje explica resultados analíticos. Las alertas y proyecciones conservan evidencia, versión y fecha; la decisión y la evaluación de acciones permanecen bajo revisión humana.</p>`;
}
