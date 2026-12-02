import test from 'node:test';
import assert from 'node:assert/strict';
import {preventiveReading,reactiveReading,predictiveReading} from '../web/intelligence-reading.js';

const profile={name:'Celda D4',count:12,recurrent_weeks:3,trend:'estable',peak_band:3};
const model={synthetic:true,evaluation:{improvement_percent:-10,model:{mae:.4},baseline:{mae:.3}}};
const forecast={available:true,experimental:true,series:[
  {date:'2026-11-30',expected:1.25,lower:0,upper:3},
  {date:'2026-12-01',expected:2.5,lower:0,upper:5}
]};

test('Una muestra escasa no produce una recomendación de refuerzo',()=>{
  const r=preventiveReading({...profile,count:2});
  assert.equal(r.ready,false);assert.match(r.action,/Completar y revisar/);
});
test('La propuesta preventiva usa la zona y franja observadas y pide evaluar el resultado',()=>{
  const r=preventiveReading(profile);
  assert.equal(r.ready,true);assert.match(r.finding,/3 de las últimas 4/);
  assert.match(r.action,/Celda D4/);assert.match(r.action,/18:00–23:59/);
  assert.match(r.meaning,/No demuestra/);assert.match(r.check,/no prueba/);
});
test('La falta de repetición no se presenta como un patrón confirmado',()=>{
  const r=preventiveReading({...profile,recurrent_weeks:1});
  assert.match(r.title,/no una repetición clara/);assert.match(r.meaning,/no justifican/);
});
test('Los avisos preventivos no se cuentan como reportes recientes o anomalías',()=>{
  const r=reactiveReading([{kind:'preventive',status:'new'},{kind:'reactive',status:'resolved'},{kind:'anomaly',status:'expired'}]);
  assert.equal(r.reports,0);assert.equal(r.anomalies,0);assert.equal(r.preventive,1);
  assert.match(r.meaning,/no demuestra que la zona sea segura/);
});
test('El reactivo orienta primero a verificar los reportes pendientes',()=>{
  const r=reactiveReading([{kind:'reactive',status:'new'},{kind:'anomaly',status:'acknowledged'}]);
  assert.equal(r.reports,1);assert.equal(r.anomalies,1);assert.match(r.action,/evidencia y posibles duplicados/);
});
test('La lectura predictiva suma medias pero conserva los intervalos diarios',()=>{
  const r=predictiveReading(forecast,model,'Celda D4');
  assert.equal(r.total,3.75);assert.match(r.interval,/0 a 5/);
  assert.match(r.verdict,/datos ficticios/);assert.match(r.action,/validar datos reales/);
  assert.match(r.comparison,/por zona y día/);
});
test('Una proyección agregada no inventa un intervalo conjunto',()=>{
  const f={...forecast,series:forecast.series.map(p=>({...p,lower:null,upper:null}))};
  assert.match(predictiveReading(f,model).interval,/no se suman/);
});
test('Un modelo que pierde frente a la referencia no sugiere planificar con él',()=>{
  const r=predictiveReading({...forecast,experimental:false},{...model,synthetic:false},'Celda D4');
  assert.match(r.verdict,/no mejoró/);assert.match(r.action,/Mantener la referencia sencilla/);
});
test('La falta de proyección se explica con un siguiente paso sin inventar cifras',()=>{
  const r=predictiveReading({available:false,reason:'Zona no representada.'},model,'Celda D4');
  assert.equal(r.available,false);assert.equal(r.total,undefined);assert.match(r.meaning,/Zona no representada/);
});

import {readableAge, readableDate} from '../web/decisions-ui.js';
test('la antigüedad de un reporte se muestra en horas o días legibles', () => {
  assert.equal(readableAge(0.4), 'hace menos de 1 h');
  assert.equal(readableAge(5.2), 'hace 5 h');
  assert.equal(readableAge(714.2), 'hace 30 días');
  assert.equal(readableAge(null), 'sin dato');
  assert.match(readableDate('2026-11-02T02:58:00-05:00'), /2 nov/);
  assert.equal(readableDate('no es fecha'), 'no es fecha');
});
