import test from 'node:test';
import assert from 'node:assert/strict';
import {radialClock,radarChart,forecastChart,zoneComparison,dataTable} from '../web/charts.js';

test('El perfil radial representa el conteo real y acepta horas sin datos',()=>{
  const svg=radialClock([3,2]);assert.ok(svg.includes('5 reportes'));assert.equal(svg.includes('NaN'),false);
});
test('El radar conserva valores crudos y su referencia de normalización',()=>{
  const html=radarChart([{name:'Celda E4',radar:{labels:['Reportes','Daño','Recurrencia','Reciente'],raw:[12,24,2,10],values:[50,100,50,25],maxima:[24,24,4,40]}}]);
  assert.ok(html.includes('Máximo de referencia'));assert.ok(html.includes('No es')||html.includes('no es'));assert.equal(html.includes('NaN'),false);
});
test('La proyección agregada no inventa un intervalo',()=>{
  const html=forecastChart([{date:'2026-11-30',expected:2.1,lower:null,upper:null,baseline:1.2}]);
  assert.equal(html.includes('fill-opacity=".15"'),false);assert.ok(html.includes('Sin intervalo representado'));
});
test('Las tablas y etiquetas no interpretan contenido como HTML',()=>{
  assert.ok(dataTable(['Campo'],[['<script>alert(1)</script>']]).includes('&lt;script&gt;'));
  assert.equal(zoneComparison([{name:'<img>',count:3,harm:5,recurrent_weeks:1,previous:null}]).includes('value="<img>"'),false);
});
