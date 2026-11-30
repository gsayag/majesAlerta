// Lecturas deterministas: explican la evidencia del motor sin inventar efectos.
const bands=['00:00–05:59','06:00–11:59','12:00–17:59','18:00–23:59'];
const number=value=>Number(value).toLocaleString('es-PE',{maximumFractionDigits:1});
export const shortDate=value=>new Date(value+'T12:00:00-05:00').toLocaleDateString('es-PE',{day:'numeric',month:'short',timeZone:'America/Lima'});

export const purposes={
  preventive:{question:'¿Dónde y cuándo conviene preparar una acción preventiva?',
    meaning:'Busca repeticiones en los reportes anteriores para orientar una revisión del entorno y coordinar medidas antes de nuevos hechos.',
    example:'Aquí decides qué zona revisar, en qué horario y quién se hará cargo. La prevención ocurre al ejecutar y evaluar esa acción.'},
  reactive:{question:'¿Qué necesita atención ahora?',
    meaning:'Destaca reportes graves recién recibidos y aumentos inusuales para que una persona los verifique y decida cómo responder.',
    example:'Aquí revisas el aviso, compruebas la evidencia, asignas un responsable y registras lo que se hizo.'},
  predictive:{question:'¿Cuántos reportes podrían registrarse en los próximos 7 días?',
    meaning:'Estima el volumen futuro de reportes para estudiar la carga de revisión. Primero comprueba si el modelo mejora una referencia sencilla.',
    example:'Aquí decides si la estimación es suficientemente útil para planificar. Un conteo estimado no señala que ocurrirá un delito concreto.'}
};

export function preventiveReading(p){
  if(!p||p.count<3)return {ready:false,title:'Aún no hay evidencia suficiente para elegir una acción',
    finding:p?`${p.count} reportes revisados en el periodo seleccionado.`:'No hay reportes revisados en esta selección.',
    meaning:'Con tan pocos registros no se puede identificar un horario consistente para priorizarlo.',
    action:'Completar y revisar los registros de la zona antes de proponer una medida basada en patrones.',
    check:'Volver a consultar cuando haya más registros comparables.'};
  const recurrent=p.recurrent_weeks>=2;
  const evidence=`${p.recurrent_weeks} de las últimas 4 semanas tuvieron al menos 3 reportes cada una.`;
  const growing=p.trend==='creciente';
  return {ready:true,title:recurrent?'Hay una repetición que conviene revisar':growing?'Los reportes recientes van en aumento':'Hay antecedentes, pero no una repetición clara',
    finding:`${p.count} reportes revisados en el periodo seleccionado. ${evidence}${growing?' El motor también detectó crecimiento al comparar los dos últimos pares de semanas.':''}`,
    meaning:recurrent?'La repetición ayuda a elegir una zona para evaluar medidas que reduzcan oportunidades de robo o hurto. No demuestra que el patrón vaya a repetirse.':growing?'Conviene revisar qué cambió y si aumentó la captación de reportes antes de decidir un refuerzo.':'Estos datos permiten una revisión inicial del entorno; no justifican por sí solos un refuerzo operativo.',
    action:p.peak_band===null?'Revisar con el municipio los lugares y condiciones de los hechos antes de fijar un horario.':
      `Proponer al municipio una revisión del entorno y coordinar presencia preventiva en ${p.name}, en la franja ${bands[p.peak_band]}. Antes de aprobarla, comprobar los lugares de los hechos y los recursos disponibles.`,
    schedule:p.peak_band===null?'Horario por acordar':bands[p.peak_band],
    check:'Registrar responsable y fechas. Después, comparar reportes de la misma zona y horario antes y después, junto con otras zonas. Una reducción por sí sola no prueba que la medida funcionó.'};
}

export function reactiveReading(alerts){
  const active=alerts.filter(a=>['new','acknowledged'].includes(a.status));
  const reports=active.filter(a=>a.kind==='reactive'), anomalies=active.filter(a=>a.kind==='anomaly');
  const preventive=active.filter(a=>a.kind==='preventive');
  return {reports:reports.length,anomalies:anomalies.length,preventive:preventive.length,
    title:reports.length?`${reports.length} ${reports.length===1?'aviso por un reporte reciente necesita':'avisos por reportes recientes necesitan'} revisión`:
      anomalies.length?'Hay un aumento inusual por comprobar':'No hay avisos reactivos pendientes en esta zona',
    meaning:reports.length?'La prioridad es comprobar los reportes recibidos. Una alerta provisional todavía no es un hecho confirmado.':
      anomalies.length?'El número reciente superó la referencia histórica. Puede deberse a más hechos, más participación o duplicados; hay que verificarlo.':
      'Esto solo describe los avisos del sistema. La ausencia de alertas no demuestra que la zona sea segura.',
    action:reports.length?'Abrir el reporte señalado, revisar su evidencia y posibles duplicados, asignar un responsable y guardar la decisión.':
      anomalies.length?'Revisar los registros de los últimos 7 días y comprobar cambios de captación o duplicados antes de decidir una respuesta.':
      'Continuar recibiendo y revisando reportes. Los avisos preventivos, si existen, se atienden como planificación.'};
}

export function predictiveReading(f,model,zone='all'){
  const area=zone==='all'?'el conjunto de zonas':zone;
  if(!f.available||!f.series?.length)return {available:false,title:'Todavía no hay una estimación disponible',
    meaning:f.reason||'Falta entrenar y evaluar el modelo con los datos de estos filtros.',
    action:model?'Revisar las condiciones pendientes del modelo antes de utilizar una estimación.':'Calcular y evaluar una estimación con el botón de abajo. El sistema probará con datos antiguos si supera una referencia sencilla.'};
  const total=f.series.reduce((sum,p)=>sum+p.expected,0);
  const peak=f.series.reduce((a,b)=>b.expected>a.expected?b:a), low=Math.min(...f.series.map(p=>p.expected));
  const worse=model&&model.evaluation.improvement_percent<=0;
  const experimental=f.experimental||model?.synthetic;
  const interval=Number.isFinite(peak.lower)&&Number.isFinite(peak.upper)?
    `Para ${shortDate(peak.date)}, el modelo dibuja un intervalo aproximado de ${peak.lower} a ${peak.upper} reportes (80 % nominal). Es un rango de conteos posibles, sujeto a la calidad del modelo; no una probabilidad de delito.`:
    'En el total de zonas se muestran valores esperados. Para consultar el rango diario de incertidumbre, selecciona una zona; los rangos de distintas zonas no se suman.';
  return {available:true,total,title:`Un promedio estimado de ${number(total)} reportes en 7 días`,
    meaning:`Para ${area}, del ${shortDate(f.series[0].date)} al ${shortDate(f.series.at(-1).date)}. Es una media estimada: puede haber más o menos reportes. Los decimales expresan un promedio, no una parte de un reporte.`,
    peak:peak.expected-low>=.1?`El mayor conteo diario esperado corresponde al ${shortDate(peak.date)}: ${number(peak.expected)} reportes en promedio.`:'La estimación diaria es similar durante los 7 días; no hay un día claramente predominante.',
    interval,
    verdict:experimental?`Solo demostración: se ha calculado con datos ficticios.${worse?' Además, en la prueba histórica no mejoró la referencia sencilla.':''}`:worse?'No se recomienda utilizar este modelo: no mejoró la referencia sencilla.':'Consultar la aprobación y los límites de la evaluación antes de planificar.',
    action:experimental?'Usar el resultado para entender el ensayo. Para planificar recursos, recopilar y validar datos reales y repetir la evaluación.':
      worse?'Mantener la referencia sencilla y revisar datos y modelo antes de usar la proyección para decidir recursos.':'Usar el volumen esperado como apoyo para organizar la revisión de reportes, junto con criterio humano y datos actualizados.',
    comparison:model?`En la prueba con datos históricos, el error medio fue de ${number(model.evaluation.model.mae)} reportes por zona y día. Una referencia basada en las mismas fechas de semanas anteriores tuvo un error de ${number(model.evaluation.baseline.mae)}. Un error menor es mejor.`:null};
}
