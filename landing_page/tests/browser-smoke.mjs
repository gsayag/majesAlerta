// Prueba funcional sin dependencias. Requiere servidor local y Edge/Chromium con CDP.
import assert from 'node:assert/strict';
import {mkdirSync,mkdtempSync,writeFileSync,readFileSync,readdirSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';

const base=process.env.MAJES_TEST_BASE||'http://127.0.0.1:18765';
const cdp=process.env.MAJES_CDP||'http://127.0.0.1:19222';
const output=process.env.MAJES_ARTIFACT_DIR||mkdtempSync(join(tmpdir(),'majes-browser-'));
mkdirSync(output,{recursive:true});
const targets=await (await fetch(cdp+'/json/list')).json();
const ws=new WebSocket(targets.find(t=>t.type==='page').webSocketDebuggerUrl);
await new Promise(resolve=>ws.addEventListener('open',resolve,{once:true}));
let sequence=0;const pending=new Map(),exceptions=[];
ws.addEventListener('message',event=>{const m=JSON.parse(event.data);if(m.id){const p=pending.get(m.id);if(!p)return;pending.delete(m.id);clearTimeout(p.timer);if(m.error)p.reject(Error(JSON.stringify(m.error)));else p.resolve(m.result);}else if(m.method==='Runtime.exceptionThrown')exceptions.push(m.params.exceptionDetails);});
ws.addEventListener('close',()=>{for(const p of pending.values()){clearTimeout(p.timer);p.reject(Error('La conexión CDP se cerró.'));}pending.clear();});
function send(method,params={}){return new Promise((resolve,reject)=>{const id=++sequence;const timer=setTimeout(()=>{pending.delete(id);reject(Error('Tiempo agotado en CDP: '+method));},10000);pending.set(id,{resolve,reject,timer});ws.send(JSON.stringify({id,method,params}));});}
async function evaluate(fn,...args){const r=await send('Runtime.evaluate',{expression:`(${fn.toString()})(...${JSON.stringify(args)})`,awaitPromise:true,returnByValue:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;}
async function wait(fn,...args){const deadline=Date.now()+180000;while(Date.now()<deadline){if(await evaluate(fn,...args))return;await new Promise(r=>setTimeout(r,100));}throw Error('Tiempo agotado: '+fn.toString());}
async function screenshot(name){const r=await send('Page.captureScreenshot',{format:'png'});writeFileSync(join(output,name),Buffer.from(r.data,'base64'));}
async function navigate(path){await send('Page.navigate',{url:base+path});}
try{
  await send('Page.enable');await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await navigate('/panel');
  await wait(()=>document.querySelector('#filter-zone')?.options.length>1&&!document.querySelector('#pdf-export')?.disabled);
  const zone=await evaluate(()=>{const el=document.querySelector('#filter-zone');el.value=[...el.options].some(o=>o.value==='Celda E4')?'Celda E4':el.options[1].value;el.dispatchEvent(new Event('change'));return el.value;});
  await wait(z=>document.querySelector('#zone-reading h2')?.textContent===z&&!document.querySelector('#pdf-export')?.disabled,zone);
  const totals=await evaluate(async()=>{const s=await (await fetch('/api/stats'+location.search)).json();return [s.total,Number(document.querySelector('.metric-value').textContent)];});
  assert.equal(totals[0],totals[1]);
  await evaluate(()=>document.querySelector('[data-view=time]').click());
  assert.ok(await evaluate(()=>document.querySelector('#radial-hours svg')!==null));
  await evaluate(()=>document.querySelector('[data-view=compare]').click());
  assert.ok(await evaluate(()=>document.querySelector('#territorial-radar svg')?.getBoundingClientRect().width>200));
  console.log('PASS selección, KPI, perfil radial, radar y comparación');
  await screenshot('dashboard-comparison.png');
  await evaluate(()=>document.querySelector('#pdf-export').click());
  await wait(()=>!!document.querySelector('#pdf-ready a'));
  const downloads=join(output,'downloads-'+Date.now());mkdirSync(downloads);
  await send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:downloads});
  await evaluate(()=>document.querySelector('#pdf-ready a').click());
  const downloadEnd=Date.now()+10000;let pdf;
  while(Date.now()<downloadEnd){pdf=readdirSync(downloads).find(n=>n.endsWith('.pdf'));if(pdf)break;await new Promise(r=>setTimeout(r,100));}
  assert.ok(pdf);assert.equal(readFileSync(join(downloads,pdf)).subarray(0,4).toString(),'%PDF');
  console.log('PASS PDF generado y descargado');
  await evaluate(()=>document.querySelector('[data-view=territory]').click());
  await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  await wait(()=>innerWidth===390);
  assert.equal(await evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
  assert.equal(await evaluate(()=>getComputedStyle(document.querySelector('#app-navigation')).display),'none');
  await evaluate(()=>document.querySelector('[data-nav-toggle]').click());
  assert.equal(await evaluate(()=>document.querySelector('[data-nav-toggle]').getAttribute('aria-expanded')),'true');
  await evaluate(()=>document.querySelector('[data-nav-toggle]').click());
  assert.equal(await evaluate(()=>{const a=document.querySelector('#filter-zone').getBoundingClientRect(),b=document.querySelector('#filter-days').getBoundingClientRect();return a.right>b.left+1&&a.top<b.bottom&&b.top<a.bottom;}),false);
  for(const name of ['time','compare','forecast','types','territory']){await evaluate(name=>document.querySelector('[data-view='+name+']').click(),name);assert.equal(await evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true,'Vista móvil '+name);}
  await screenshot('dashboard-mobile.png');console.log('PASS móvil sin desbordamiento y navegación accesible');
  const password=process.env.MAJES_TEST_PASSWORD||'MajesDemo2026!';
  assert.equal(await evaluate(async password=>(await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password})})).status,password),200);
  // Solo se simula la latencia del componente lingüístico; nunca se consume una API externa.
  await send('Page.addScriptToEvaluateOnNewDocument',{source:`
    (()=>{const nativeFetch=window.fetch.bind(window);
    window.fetch=async(...args)=>{
      if(String(args[0]).split('?')[0]==='/api/admin/ai-analysis'){
        const f=JSON.parse(args[1].body);delete f.refresh;
        const s=await (await nativeFetch('/api/stats?'+new URLSearchParams(f))).json();
        await new Promise(r=>setTimeout(r,1000));
        return new Response(JSON.stringify({source:'reglas',model:null,notice:'Respuesta lingüística de prueba',generated_at:new Date().toISOString(),analysis:{resumen:'Consulta de prueba',zonas_prioritarias:[],patrones:[],limitaciones:[]},context:{totales:{validados:s.total},periodo:{desde:s.period.start,hasta:s.period.end}},map_cells:s.cells}),{headers:{'Content-Type':'application/json'}});
      }
      const response=await nativeFetch(...args);
      if(String(args[0]).split('?')[0]==='/api/config')return new Response(JSON.stringify({...await response.json(),ai_available:true}),{headers:{'Content-Type':'application/json'}});
      return response;
    };})();`});
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await navigate('/analisis?zone='+encodeURIComponent(zone));
  await wait(()=>!!document.querySelector('#mode-preventive')&&!!document.querySelector('#filter-zone'));
  assert.ok(await evaluate(()=>!document.querySelector('.mode-purpose')&&!!document.querySelector('.priority-dial svg')));
  assert.ok(await evaluate(()=>document.querySelector('.decision-facts').textContent.includes('Acción propuesta')));
  await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  for(const mode of ['reactive','predictive','plan','preventive']){
    await evaluate(mode=>document.querySelector('#mode-'+mode).click(),mode);
    assert.equal(await evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true,'Inteligencia móvil '+mode);
    assert.ok(await evaluate(()=>!!document.querySelector('#mode-content h2')));
  }
  await screenshot('intelligence-decision-mobile.png');
  await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await screenshot('intelligence-decision.png');
  await evaluate(()=>document.querySelector('.supporting-analysis').open=true);
  assert.ok(await evaluate(()=>document.querySelector('#intelligence-workspace .radar-chart')?.getBoundingClientRect().width>200));
  await evaluate(()=>document.querySelector('#intelligence-workspace .radar-chart').scrollIntoView({block:'center'}));await screenshot('intelligence-preventive.png');
  await evaluate(()=>document.querySelector('#ai-run').click());
  await evaluate(()=>{const el=document.querySelector('#filter-days');el.value='7';el.dispatchEvent(new Event('change'));});
  await new Promise(r=>setTimeout(r,1400));
  assert.equal(await evaluate(()=>document.querySelector('#ai-summary').children.length),0);
  console.log('PASS respuesta lingüística anterior descartada al cambiar filtros');
  await evaluate(()=>{const el=document.querySelector('#filter-days');el.value='30';el.dispatchEvent(new Event('change'));});
  await wait(()=>!!document.querySelector('#mode-predictive'));
  await evaluate(()=>document.querySelector('#mode-predictive').click());
  const beforeModel=await evaluate(()=>Number(document.querySelector('[data-export-model]')?.dataset.exportModel||0));
  await evaluate(()=>document.querySelector('#train-model').click());
  await wait(id=>Number(document.querySelector('[data-export-model]')?.dataset.exportModel||0)>id,beforeModel);
  assert.ok(await evaluate(()=>document.querySelector('#mode-content').textContent.includes('datos ficticios')));
  assert.ok(await evaluate(()=>document.querySelector('#mode-content .forecast-chart')!==null));
  assert.equal(await evaluate(()=>document.querySelector('[data-approve-model]').disabled),true);
  await evaluate(()=>document.querySelector('#mode-content .forecast-chart').scrollIntoView({block:'center'}));await screenshot('intelligence-predictive.png');
  await evaluate(()=>{const slider=document.querySelector('[data-scenario-slider]');slider.value='150';slider.dispatchEvent(new Event('input'));});
  assert.ok(await evaluate(()=>document.querySelector('#scenario-factor').textContent.includes('150')));
  console.log('PASS entrenamiento, evaluación temporal, proyección, escenario y bloqueo de aprobación sintética');
  const report=await evaluate(async()=>{const res=await fetch('/api/reports',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({dataset:new URLSearchParams(location.search).get('dataset')||'current',subtype:'persona',occurred_at:new Date().toISOString().replace('Z','+00:00'),description:'Reporte ficticio para probar el monitor reactivo.',lat:-16.357,lng:-72.187,weapon:true,injury:true,force:'violencia',value_band:'medio',consent:true,client_request_id:crypto.randomUUID()})});if(!res.ok)throw Error(await res.text());return res.json();});
  await evaluate(()=>document.querySelector('#monitor-refresh').click());
  await wait(()=>!!document.querySelector('#mode-reactive'));
  await evaluate(()=>document.querySelector('#mode-reactive').click());
  await wait(id=>document.querySelector('#mode-content').textContent.includes(id),report.id);
  const alertId=await evaluate(async id=>{const r=await (await fetch('/api/admin/intelligence?zone=Celda%20E4&dataset='+(new URLSearchParams(location.search).get('dataset')||'current'))).json();return r.alerts.find(a=>a.evidence.report_id===id).id;},report.id);
  await evaluate(id=>{const f=document.querySelector('.alert-update[data-id="'+id+'"]');f.elements.status.value='acknowledged';f.elements.assignee.value='Revisor de prueba';f.elements.note.value='Caso sintético revisado en navegador.';f.requestSubmit();},alertId);
  await wait(()=>[...document.querySelectorAll('.alert-card .badge')].some(b=>b.textContent==='En revisión'));
  await screenshot('intelligence-reactive.png');console.log('PASS recepción móvil/API, alerta provisional, revisión y persistencia');
  await evaluate(()=>document.querySelector('#mode-preventive').click());
  const canCreate=await evaluate(()=>!!document.querySelector('.proposal-form'));
  if(canCreate){
    await evaluate(()=>{const form=document.querySelector('.proposal-form');form.closest('details').open=true;form.elements.responsible.value='Equipo de prueba';form.requestSubmit();});
    await wait(()=>document.querySelector('#mode-content').textContent.includes('Propuesta #'));
  }
  const action=await evaluate(async()=>{const d=await (await fetch('/api/admin/actions?dataset='+(new URLSearchParams(location.search).get('dataset')||'current'))).json();return d.actions.find(a=>a.policy_version==='decision-policy-4.0');});
  assert.ok(action);assert.equal(action.zone,zone);assert.equal(action.status,'pendiente');assert.ok(JSON.parse(action.evidence_json).evidence);
  await evaluate(()=>document.querySelector('#mode-plan').click());
  assert.ok(await evaluate(()=>document.querySelector('#mode-content').textContent.includes('Plan de intervención sugerido')));
  await screenshot('intelligence-plan.png');
  await evaluate(()=>document.querySelector('#mode-quality').click());
  assert.ok(await evaluate(()=>!!document.querySelector('#coverage-form')&&!!document.querySelector('#user-form')));
  await screenshot('intelligence-quality.png');console.log('PASS propuesta trazable, plan integrado, cobertura, calidad y cuentas');
  const selectedDataset=await evaluate(()=>new URLSearchParams(location.search).get('dataset')||'current');
  await navigate('/gestion?report='+encodeURIComponent(report.id)+'&dataset='+selectedDataset);
  await wait(id=>document.querySelector('#review-detail h2')?.textContent===id,report.id);
  await evaluate(()=>{document.querySelector('#search-report').value='';document.querySelector('#search-report').dispatchEvent(new Event('input'));});
  await wait(()=>document.querySelectorAll('.report-row').length===100);
  await evaluate(()=>document.querySelector('#load-more-reports').click());
  await wait(()=>document.querySelectorAll('.report-row').length>100);
  console.log('PASS revisión directa de reporte y paginación');
  const backup=await evaluate(async()=>{const r=await fetch('/api/admin/backup?dataset='+(new URLSearchParams(location.search).get('dataset')||'current'));const b=new Uint8Array(await r.arrayBuffer());return {status:r.status,header:new TextDecoder().decode(b.slice(0,15))};});
  assert.equal(backup.status,200);assert.equal(backup.header,'SQLite format 3');console.log('PASS respaldo privado íntegro');
  await navigate('/metodologia');await wait(()=>!!document.querySelector('.workflow-diagram'));
  assert.deepEqual(exceptions,[]);console.log('PASS metodología y ausencia de excepciones JavaScript');
  console.log('Artefactos de prueba: '+output);
}finally{ws.close();}
process.exit(0);
