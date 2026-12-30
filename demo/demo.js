// Draws the table and the record of one cell from data.json. Text is only ever set as text, never as HTML.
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
    make('tbody', {}, row('Before 2026', cell.before), row('2026, kept aside', cell.after)));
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
  const day = new Date(`${data.as_of}T12:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
  $('as-of').textContent = ` from ${day}`;
  matrix(data, choose);
  const first = data.cells.find((c) => c.name === 'AMZN' && c.days === 20) ?? data.cells[0];
  choose(first, first.button);
}

fetch('data.json').then((r) => (r.ok ? r.json() : Promise.reject(r.status))).then(show).catch(() => {
  $('problem').hidden = false;
  $('detail').hidden = true;
});
