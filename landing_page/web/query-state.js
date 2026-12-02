export const defaultFilters = {days:'30', subtype:'all', band:'all', family:'all', zone:'all', dataset:'current'};

export function readFilters(search) {
  const params = new URLSearchParams(search), result = {...defaultFilters};
  const values = {days:['7','30','60','90','180','365','540','730'], dataset:['current','expanded'], subtype:['all','persona','negocio','vivienda','vehiculo'],
    band:['all','0','1','2','3'], family:['all','hurto','robo']};
  for (const [key, allowed] of Object.entries(values)) if (allowed.includes(params.get(key))) result[key] = params.get(key);
  const zone = params.get('zone');
  if (zone === 'all' || /^Celda [A-Z][1-9]\d?$/.test(zone || '')) result.zone = zone;
  return result;
}

export function createRequestGate() {
  let revision = 0;
  const signature = filters => new URLSearchParams(Object.entries(filters).sort()).toString();
  return {
    begin(filters) { return {revision:++revision, signature:signature(filters)}; },
    invalidate() { revision++; },
    accepts(token, filters) { return token.revision === revision && token.signature === signature(filters); }
  };
}

export function submissionId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(24)), byte => byte.toString(16).padStart(2,'0')).join('');
}
