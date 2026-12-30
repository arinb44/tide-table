// Draws the table and the record of one cell from data.json, and the map from map.json. Text is only ever set as text, never as HTML.
const $ = (id) => document.getElementById(id);
const NS = 'http://www.w3.org/2000/svg';
const make = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
};
const draw = (tag, attributes, text) => {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
};
const share = (x) => (x === null ? '–' : `${Math.round(x * 100)}%`);
const signed = (x, digits = 0) => {
  if (x === null) return '–';
  const n = (Math.abs(x) * 100).toFixed(digits);
  return `${Number(n) === 0 ? '' : x < 0 ? '−' : '+'}${n}%`;
};
const steps = [0.1, 0.2, 0.4];
const day = (date) => new Date(`${date}T12:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });

function matrix(data, choose) {
  const days = [...new Set(data.cells.map((c) => c.days))];
  const head = make('tr', {}, make('th', { scope: 'col', textContent: 'Name' }), ...days.map((d) => make('th', { scope: 'col', textContent: `${d} days` })));
  const rows = data.names.map(({ name, title, industry }) => {
    const buttons = data.cells.filter((c) => c.name === name).map((cell) => {
      const width = Math.round((cell.high - cell.low) * 100) / 100;
      const button = make('button', { type: 'button', className: `w${steps.filter((s) => width >= s).length}`, textContent: `${signed(cell.low)} to ${signed(cell.high)}` });
      button.setAttribute('aria-pressed', 'false');
      button.setAttribute('aria-label', `${name}, ${cell.days} days: ${button.textContent}`);
      button.addEventListener('click', () => choose(cell, button));
      cell.button = button;
      return make('td', {}, button);
    });
    return make('tr', { className: industry ? 'stock' : '' }, make('th', { scope: 'row', textContent: name, title: title ?? '' }), ...buttons);
  });
  $('matrix').append(make('thead', {}, head), make('tbody', {}, ...rows));
}

function chart(cell) {
  const [W, H, left, top, bottom] = [640, 260, 48, 26, 30];
  const y = (v) => top + (1 - v) * (H - top - bottom);
  const slot = (W - left) / cell.years.length;
  const svg = draw('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': cell.years.map(([year, inside]) => `${year}: ${share(inside)}`).join(', ') });
  for (const v of [0, 0.5, 1]) {
    svg.append(draw('line', { class: 'axis', x1: left, x2: W, y1: y(v), y2: y(v) }), draw('text', { x: left - 8, y: y(v) + 4, 'text-anchor': 'end' }, share(v)));
  }
  cell.years.forEach(([year, inside, size], i) => {
    const x = left + slot * i + slot / 2;
    const bar = draw('rect', { class: size < 200 ? 'bar part' : 'bar', x: x - 24, width: 48, y: y(inside), height: y(0) - y(inside), rx: 3 });
    bar.append(draw('title', {}, `${year}: ${share(inside)} of ${size} days`));
    svg.append(bar, draw('text', { class: 'value', x, y: Math.max(y(inside), y(0.8)) + 24, 'text-anchor': 'middle' }, share(inside)), draw('text', { x, y: H - 8, 'text-anchor': 'middle' }, year));
  });
  svg.append(draw('line', { class: 'goal', x1: left, x2: W, y1: y(0.8), y2: y(0.8) }));
  $('chart').replaceChildren(svg);
}

function record(cell) {
  const row = (label, r) => make('tr', {}, make('th', { scope: 'row', textContent: label }),
    ...(r ? [share(r.inside), signed(r.skill, 1), String(r.samples)] : ['–', '–', '–']).map((textContent) => make('td', { textContent })));
  $('record').replaceChildren(
    make('thead', {}, make('tr', {}, ...['Forecasts', 'Inside the range (goal 80%)', 'Skill', 'Separate samples'].map((textContent) => make('th', { scope: 'col', textContent })))),
    make('tbody', {}, row('Before 2026', cell.before), row('Since 2026, kept aside', cell.after)));
}

function show(data) {
  let pressed;
  const choose = (cell, button) => {
    pressed?.setAttribute('aria-pressed', 'false');
    (pressed = button).setAttribute('aria-pressed', 'true');
    const { title } = data.names.find((n) => n.name === cell.name);
    $('detail-title').textContent = `${cell.name}${title ? `, ${title}` : ''}: ${cell.days} trading days`;
    $('summary').textContent = `Likely to move between ${signed(cell.low)} and ${signed(cell.high)} from its last price, dividends included.`
      + (cell.uses_model ? '' : ' The model is not used here, because it did not beat “no change”.');
    $('chart-note').textContent = `Dashed line: the goal of 80%. Paler bars: fewer than 200 forecast days. Neighbouring days share most of their outcome${cell.days === 60 ? ', so at 60 days each bar rests on at most about four separate periods' : ''}.`;
    chart(cell);
    record(cell);
  };
  $('as-of').textContent = ` from ${day(data.as_of)}`;
  matrix(data, choose);
  const first = data.cells.find((c) => c.name === 'AMZN' && c.days === 20) ?? data.cells[0];
  choose(first, first.button);
}

fetch('data.json').then((r) => (r.ok ? r.json() : Promise.reject(r.status))).then(show).catch(() => {
  $('problem').hidden = false;
  $('detail').hidden = true;
});

// The map is drawn by the dashboard's own files, unchanged: world_map.js moves the finished drawing from map.json.
const COLORS = { container: '#338ced', tanker: '#e76624', dry_bulk: '#00a888', other: '#808080', conflict: '#eb6263', route: '#9887ef', land: '#333333', coast: '#5a5a5a' };

function list(caption, rows) {
  return make('table', {}, make('caption', { textContent: caption }),
    make('tbody', {}, ...rows.map(([name, value]) => make('tr', {}, make('th', { scope: 'row', textContent: name }), make('td', { textContent: value })))));
}

function supplyChain(data, moveable) {
  const host = $('map').attachShadow({ mode: 'open' }); // keeps the map's styles away from the page
  host.append(make('link', { rel: 'stylesheet', href: 'world_map.css' }));
  let stop;
  const choose = () => {
    const chosen = data.commodities[$('commodity').selectedIndex];
    stop?.();
    stop = moveable({ data: { svg: chosen.svg.replace('LAND', data.land), details: chosen.details, colors: COLORS }, parentElement: host });
    host.querySelector('.key').lastElementChild.remove(); // reported strikes, which this page leaves out
    $('flow-title').textContent = `${chosen.name}, ${chosen.year}`;
    $('flow').textContent = `Of the imports followed, ${chosen.by_sea} have a sea route here, and ${chosen.in_conflict} are on a route that passes a named conflict. The lines drawn are ${chosen.drawn} of what goes by sea.`;
    $('lists').replaceChildren(list('Main exporters', chosen.exporters), list('Main importers', chosen.importers), list('Straits passed, share of sea trade', chosen.straits));
  };
  $('commodity').append(...data.commodities.map(({ name }) => make('option', { textContent: name })));
  $('commodity').addEventListener('change', choose);
  $('map-as-of').textContent = ` up to ${day(data.as_of)}`;
  $('conflicts').append(...data.conflicts.map(({ name, since, places, sources }) => make('li', {}, `${name}, since ${day(since)}: ${places.join(', ')} (`,
    ...sources.flatMap((href, i) => [i ? ', ' : '', make('a', { href, textContent: `source ${i + 1}`, rel: 'noopener noreferrer' })]), ')')));
  choose();
}

Promise.all([fetch('map.json').then((r) => (r.ok ? r.json() : Promise.reject(r.status))), import('./world_map.js')])
  .then(([data, map]) => supplyChain(data, map.default)).catch(() => $('chain').replaceChildren(make('p', { textContent: 'The map could not be loaded. Please reload the page.' })));
