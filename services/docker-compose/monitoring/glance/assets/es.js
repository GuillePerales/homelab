// Glance no tiene traducciones: cambia sus textos fijos al español. Solo toca los
// widgets de fábrica, para no traducir por error títulos de películas o series.
(() => {
  const meses = { January: 'enero', February: 'febrero', March: 'marzo', April: 'abril', May: 'mayo', June: 'junio',
    July: 'julio', August: 'agosto', September: 'septiembre', October: 'octubre', November: 'noviembre', December: 'diciembre' };
  const textos = { ...meses,
    Monday: 'lunes', Tuesday: 'martes', Wednesday: 'miércoles', Thursday: 'jueves', Friday: 'viernes', Saturday: 'sábado', Sunday: 'domingo',
    Mo: 'lu', Tu: 'ma', We: 'mi', Th: 'ju', Fr: 'vi', Sa: 'sá', Su: 'do',
    'Clear Sky': 'Despejado', 'Mainly Clear': 'Casi despejado', 'Partly Cloudy': 'Parcialmente nublado', Overcast: 'Cubierto',
    Fog: 'Niebla', 'Rime Fog': 'Niebla helada', Drizzle: 'Llovizna', Rain: 'Lluvia', 'Moderate Rain': 'Lluvia moderada',
    'Heavy Rain': 'Lluvia fuerte', 'Freezing Rain': 'Lluvia helada', Snow: 'Nieve', 'Moderate Snow': 'Nieve moderada',
    'Heavy Snow': 'Nieve fuerte', 'Snow Grains': 'Cinarra', Thunderstorm: 'Tormenta',
    'Show more': 'Ver más', 'Show less': 'Ver menos' };
  const zonas = '.widget-type-weather, .widget-type-clock, .widget-type-calendar, [class*="expand-toggle"]';
  const traduce = (texto) => {
    const t = texto.trim();
    if (textos[t]) return texto.replace(t, textos[t]);
    let m;
    if ((m = t.match(/^Feels like (.+)$/))) return `Sensación de ${m[1]}`;
    if ((m = t.match(/^(\d{1,2}) ([A-Z][a-z]+)$/)) && meses[m[2]]) return `${m[1]} de ${meses[m[2]]}`;
    if ((m = t.match(/^([A-Z][a-z]+) (\d{4})$/)) && meses[m[1]]) return `${meses[m[1]]} ${m[2]}`;
    return texto;
  };
  const repasa = () => document.querySelectorAll(zonas).forEach((zona) => {
    const it = document.createTreeWalker(zona, NodeFilter.SHOW_TEXT);
    for (let n = it.nextNode(); n; n = it.nextNode()) {
      const nuevo = traduce(n.nodeValue);
      if (nuevo !== n.nodeValue) n.nodeValue = nuevo;
    }
  });
  new MutationObserver(repasa).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
  repasa();
})();
