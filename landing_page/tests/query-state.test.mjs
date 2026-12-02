import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequestGate, readFilters, submissionId} from '../web/query-state.js';
import {bandFromText} from '../web/actions-ui.js';
import {comparisonChart} from '../web/analysis-ui.js';

test('Una respuesta anterior no corresponde al filtro nuevo, incluso si luego se restaura',()=>{
  const gate=createRequestGate(), filters=readFilters('');
  const first=gate.begin(filters);
  filters.days='7';gate.invalidate();
  assert.equal(gate.accepts(first,filters),false);
  filters.days='30';
  assert.equal(gate.accepts(first,filters),false);
  const second=gate.begin(filters);
  assert.equal(gate.accepts(second,filters),true);
});
test('Solo la consulta más reciente puede actualizar la pantalla',()=>{
  const gate=createRequestGate(), filters=readFilters('?zone=Celda%20E4&family=hurto');
  const first=gate.begin(filters), second=gate.begin(filters);
  assert.equal(gate.accepts(first,filters),false);
  assert.equal(gate.accepts(second,filters),true);
});
test('Los filtros se recuperan de enlaces y se rechazan valores no admitidos',()=>{
  assert.deepEqual(readFilters('?days=7&family=hurto&zone=Celda%20E4'),{days:'7',subtype:'all',band:'all',family:'hurto',zone:'Celda E4',dataset:'current'});
  assert.equal(readFilters('?days=999&zone=%3Cscript%3E').days,'30');
  assert.equal(readFilters('?zone=Celda%20A0').zone,'all');
});
test('Un horario cruzando medianoche no se reduce a una franja incorrecta',()=>{
  assert.equal(bandFromText('22:00–02:00'),'all');
  assert.equal(bandFromText('18:00–23:59'),'3');
  assert.equal(bandFromText('00:00–05:59 y 18:00–23:59'),'all');
});
test('Historia reservada no se dibuja como cero',()=>{
  const svg=comparisonChart([{date:'2026-11-29',count:4,previous_date:'2026-11-22',previous_count:null}]);
  assert.equal(svg.includes('stroke="#bb8044"'),false);
  assert.equal(svg.includes('Reservado'),true);
});
test('Identificadores de envío aleatorios y compatibles con la API',()=>{
  const first=submissionId(), second=submissionId();
  assert.match(first,/^[a-f0-9]{48}$/);
  assert.notEqual(first,second);
});
