// Draws the ranges and their record from data.json, and the map from map.json. Text is only ever set as text, never as HTML.
const $ = (id) => document.getElementById(id);
const NS = 'http://www.w3.org/2000/svg';
const calm = matchMedia('(prefers-reduced-motion: reduce)');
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
const place = (node, values) => { for (const [key, value] of Object.entries(values)) node.style.setProperty(`--${key}`, value); return node; };
const share = (x) => (x === null ? '–' : `${Math.round(x * 100)}%`);
const signed = (x, digits = 0) => {
  if (x === null) return '–';
  const n = (Math.abs(x) * 100).toFixed(digits);
  return `${Number(n) === 0 ? '' : x < 0 ? '−' : '+'}${n}%`;
};
const day = (date) => new Date(`${date}T12:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
const load = (file) => fetch(file).then((r) => (r.ok ? r.json() : Promise.reject(r.status)));

// Runs a movement when its place comes into view, once. Without it everything is already in its final state.
const onSight = (node, name) => {
  const sight = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return;
    sight.disconnect();
    if (calm.matches) return;
    node.classList.add(name);
    setTimeout(() => node.classList.remove(name), 4000);
  }, { threshold: 0.15 });
  sight.observe(node);
};

const choices = (box, name, options, chosen, change) => box.append(...options.map(([value, text]) => {
  const input = make('input', { type: 'radio', name, value, checked: value === chosen });
  input.addEventListener('change', () => change(value));
  return make('label', {}, input, make('span', { textContent: text }));
}));

// ---- One lamp for each cell, lit where the model beat “no change” ----
function board(data, days) {
  const lit = data.cells.filter((cell) => cell.uses_model).length;
  for (const d of days) {
    $('board').append(make('span', { className: 'row-name', textContent: `${d} days` }));
    data.names.forEach(({ name }, i) => $('board').append(place(
      make('i', { className: data.cells.find((c) => c.name === name && c.days === d).uses_model ? 'lamp lit' : 'lamp' }), { at: i })));
  }
  place($('board'), { names: data.names.length });
  $('board').setAttribute('aria-label', `${data.cells.length} lamps, one for each name and time ahead. Lit: ${lit}.`);
  onSight($('board'), 'sweep');
}

// ---- The table of ranges. All bars share one scale, with the last price at the same place ----
function matrix(data, days, choose) {
  const least = Math.min(...data.cells.map((c) => c.low)), most = Math.max(...data.cells.map((c) => c.high));
  const at = (x) => `${((x - least) / (most - least)) * 100}%`;
  place($('matrix'), { zero: at(0) });
  const head = make('tr', {}, make('th', { scope: 'col', textContent: 'Name' }), ...days.map((d) => {
    const cell = make('th', { scope: 'col', textContent: `${d} days` });
    cell.dataset.days = d;
    return cell;
  }));
  const rows = data.names.map(({ name, title, industry }) => {
    const cells = data.cells.filter((c) => c.name === name).map((cell) => {
      const text = `${signed(cell.low)} to ${signed(cell.high)}`;
      const button = make('button', { type: 'button' }, make('span', { className: 'numbers', textContent: text }),
        make('span', { className: 'track' }, place(make('i'), { from: at(cell.low), to: at(cell.high) })));
      button.setAttribute('aria-pressed', 'false');
      button.setAttribute('aria-label', `${name}, ${cell.days} days: ${text}`);
      button.addEventListener('click', () => choose(cell));
      cell.button = button;
      const box = make('td', {}, button);
      box.dataset.days = cell.days;
      return box;
    });
    const label = make('th', { scope: 'row' }, make('span', { className: 'name', textContent: name }));
    if (title) label.append(make('span', { className: 'company', textContent: title }));
    return make('tr', { className: industry ? 'stock' : 'industry' }, label, ...cells);
  });
  $('matrix').append(make('thead', {}, head), make('tbody', {}, ...rows));
  onSight($('matrix'), 'spread');
}

// ---- The beam: how the range of one name widens with time ----
function beam(data, days) {
  const [least, most] = [Math.min(...data.cells.map((c) => c.low)), Math.max(...data.cells.map((c) => c.high))];
  let now, frame;
  const paint = ({ edges, x: chosen }, cell) => {
    const W = $('beam').clientWidth, H = $('beam').clientHeight;
    const [left, right, top, bottom] = [14, 52, 14, 24];
    const x = (d) => left + (d / days.at(-1)) * (W - left - right);
    const y = (v) => top + ((most - v) / (most - least)) * (H - top - bottom);
    const lows = edges.slice(0, days.length), highs = edges.slice(days.length);
    const upper = [[0, 0], ...days.map((d, i) => [d, highs[i]])].map(([d, v]) => `${x(d)} ${y(v)}`);
    const lower = [[0, 0], ...days.map((d, i) => [d, lows[i]])].map(([d, v]) => `${x(d)} ${y(v)}`);
    // the edges between two calculated days are straight, so the chosen line ends on them while it moves
    const on = (values) => {
      const i = Math.max(0, days.findIndex((d) => chosen <= d + 1e-6));
      const [d0, v0] = i ? [days[i - 1], values[i - 1]] : [0, 0];
      return v0 + ((values[i] - v0) * (chosen - d0)) / (days[i] - d0);
    };
    const [low, high] = [on(lows), on(highs)];
    const svg = draw('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `${cell.name}: ${data.cells.filter((c) => c.name === cell.name).map((c) => `${c.days} days, ${signed(c.low)} to ${signed(c.high)}`).join('; ')}` });
    const light = draw('linearGradient', { id: 'light', x1: 0, x2: 1, y1: 0, y2: 0 });
    light.append(draw('stop', { offset: 0, class: 'near' }), draw('stop', { offset: 0.3, class: 'middle' }), draw('stop', { offset: 1, class: 'far' }));
    svg.append(light,
      draw('path', { class: 'cone', d: `M${upper.join('L')}L${[...lower].reverse().join('L')}Z` }),
      draw('path', { class: 'rim', d: `M${upper.join('L')}M${lower.join('L')}` }),
      draw('line', { class: 'level', x1: left, x2: W - right, y1: y(0), y2: y(0) }),
      draw('text', { class: 'level-name', x: W - right + 6, y: y(0) + 4 }, 'last'),
      draw('text', { class: 'level-name', x: W - right + 6, y: y(0) + 18 }, 'price'),
      ...days.map((d) => draw('text', { class: 'days', x: x(d), y: H - 4, 'text-anchor': 'middle' }, d === days.at(-1) ? `${d} days` : `${d}`)),
      draw('line', { class: 'span', x1: x(chosen), x2: x(chosen), y1: y(high), y2: y(low) }),
      draw('circle', { class: 'source', cx: x(0), cy: y(0), r: 5 }),
      draw('text', { class: 'end', x: x(chosen) + 7, y: Math.max(12, y(high) + 1) }, signed(cell.high)),
      draw('text', { class: 'end', x: x(chosen) + 7, y: Math.min(H - bottom, y(low) + 11) }, signed(cell.low)));
    $('beam').replaceChildren(svg);
  };
  const state = (cell) => {
    const own = data.cells.filter((c) => c.name === cell.name);
    return { edges: [...own.map((c) => c.low), ...own.map((c) => c.high)], x: cell.days };
  };
  let shown;
  new ResizeObserver(() => { if (now) { cancelAnimationFrame(frame); paint(now = state(shown), shown); } }).observe($('beam'));
  return (cell) => {
    const from = now, to = state(cell), began = performance.now();
    shown = cell;
    cancelAnimationFrame(frame);
    const step = (time) => {
      const part = !from || calm.matches ? 1 : Math.min(1, Math.max(0, (time - began) / 380)), eased = 1 - (1 - part) ** 3;
      const mix = (a, b) => a + (b - a) * eased;
      now = part === 1 ? to : { edges: to.edges.map((v, i) => mix(from.edges[i], v)), x: mix(from.x, to.x) };
      paint(now, cell);
      if (part < 1) frame = requestAnimationFrame(step);
    };
    step(began);
  };
}

function chart(cell) {
  const box = make('div', { className: 'years' }, ...cell.years.map(([year, inside, size]) => place(
    make('div', { className: `year${size < 200 ? ' part' : ''}${inside < 0.25 ? ' low' : ''}`, title: `${year}: ${share(inside)} of ${size} days` },
      make('span', { className: 'column' }, make('i'), make('b', { textContent: share(inside) })), make('span', { textContent: year })), { inside: inside ?? 0 })));
  box.setAttribute('role', 'img');
  box.setAttribute('aria-label', cell.years.map(([year, inside]) => `${year}: ${share(inside)}`).join(', '));
  $('chart').replaceChildren(box);
}

function record(cell) {
  const row = (label, r) => make('tr', {}, make('th', { scope: 'row', textContent: label }),
    ...(r ? [share(r.inside), signed(r.skill, 1), String(r.samples)] : ['–', '–', '–']).map((textContent) => make('td', { textContent })));
  $('record').replaceChildren(
    make('thead', {}, make('tr', {}, ...['Forecasts', 'Inside (goal 80%)', 'Skill', 'Separate samples'].map((textContent) => make('th', { scope: 'col', textContent })))),
    make('tbody', {}, row('Before 2026', cell.before), row('Since 2026, kept aside', cell.after)));
}

// ---- All cells against the goal, before 2026 and since ----
function strips(data, days) {
  const all = data.cells.flatMap((c) => [c.before, c.after].filter(Boolean).map((r) => r.inside));
  const floor = Math.floor(Math.min(...all, 0.7) * 10) / 10;
  const at = (v) => ((v - floor) / (1 - floor)) * 100;
  const ticks = Array.from({ length: Math.round((1 - floor) * 10) + 1 }, (_, i) => floor + i / 10).filter((v) => Math.round(v * 10) % 2 === 0);
  const rows = days.map((d) => {
    const dots = data.cells.filter((c) => c.days === d).map((cell) => (cell.dot = make('i', { className: 'dot', title: cell.name })));
    return make('div', { className: 'strip' }, make('span', { className: 'row-name', textContent: `${d} days` }), make('div', { className: 'lane' }, ...dots, make('b', { className: 'far-name' })));
  });
  $('strips').append(...rows, make('div', { className: 'scale' }, ...ticks.map((v) => place(make('span', { textContent: share(v), className: Math.round(v * 10) === 8 ? 'goal' : '' }), { at: at(v) }))));
  place($('strips'), { goal: at(0.8) });
  let period = 'before';
  const arrange = () => {
    days.forEach((d, i) => {
      const lane = rows[i].lastElementChild, size = Number(getComputedStyle($('strips')).getPropertyValue('--dot')), step = ((size + 2) / lane.clientWidth) * 100;
      const cells = data.cells.filter((c) => c.days === d), here = cells.filter((c) => c[period]).sort((a, b) => a[period].inside - b[period].inside);
      const taken = [];
      for (const cell of cells) cell.dot.hidden = !cell[period];
      for (const cell of here) {
        const x = at(cell[period].inside);
        const level = [0, 1, -1, 2, -2, 3, -3, 4, -4].find((l) => !taken.some((t) => t.level === l && x - t.x < step)) ?? 0;
        taken.push({ x, level });
        place(cell.dot, { x, level });
      }
      const [lowest] = here;
      lane.lastElementChild.textContent = lowest ? `${lowest.name} ${share(lowest[period].inside)}` : '';
      lane.lastElementChild.classList.toggle('right', taken[0]?.x < 25);
      if (lowest) place(lane.lastElementChild, { x: taken[0].x, level: taken[0].level });
    });
    const known = data.cells.filter((c) => c[period]);
    const lowest = known.reduce((a, b) => (b[period].inside < a[period].inside ? b : a)), highest = known.reduce((a, b) => (b[period].inside > a[period].inside ? b : a));
    const words = (c) => `${c.name} at ${c.days} days, ${share(c[period].inside)}`;
    const long = known.filter((c) => c.days === days.at(-1)).map((c) => c[period].samples), [few, many] = [Math.min(...long), Math.max(...long)];
    const text = `Lowest: ${words(lowest)}. Highest: ${words(highest)}.`;
    $('test-note').textContent = `${text} At ${days.at(-1)} days each light rests on only ${few === many ? few : `${few} to ${many}`} separate samples.`
      + (period === 'after' ? ' These days had no part in choosing the method.' : '');
    $('strips').setAttribute('aria-label', `How often outcomes fell inside the range, ${period === 'after' ? 'since 2026' : 'before 2026'}. ${text}`);
  };
  choices($('period'), 'period', [['before', 'Before 2026'], ['after', 'Since 2026, kept aside']], period, (value) => { period = value; arrange(); });
  new ResizeObserver(arrange).observe($('strips'));
}

function show(data) {
  const days = [...new Set(data.cells.map((c) => c.days))];
  const light = beam(data, days);
  let chosen;
  const choose = (cell) => {
    chosen?.button.setAttribute('aria-pressed', 'false');
    chosen?.dot.classList.remove('chosen');
    chosen = cell;
    cell.button.setAttribute('aria-pressed', 'true');
    cell.dot.classList.add('chosen');
    $('matrix').dataset.show = cell.days; // a phone shows one column at a time
    $('days').querySelector(`[value="${cell.days}"]`).checked = true;
    const { title } = data.names.find((n) => n.name === cell.name);
    $('detail-title').replaceChildren(make('span', { textContent: title ?? cell.name }), ` ${cell.days} trading days`);
    $('summary').textContent = `${cell.name}, ${cell.days} trading days: likely to move between ${signed(cell.low)} and ${signed(cell.high)} from its last price, dividends included.`
      + (cell.uses_model ? '' : ' The model is not used here, because it did not beat “no change”.');
    $('chart-note').textContent = `By year of the forecast. Dashed line: the goal of 80%. Paler bars: fewer than 200 forecast days. Neighbouring days share most of their outcome${cell.days === 60 ? ', so at 60 days each bar rests on at most about four separate periods' : ''}.`;
    light(cell);
    chart(cell);
    record(cell);
  };
  $('as-of').textContent = `Data up to ${day(data.as_of)}`;
  board(data, days);
  matrix(data, days, choose);
  strips(data, days);
  const first = data.cells.find((c) => c.name === 'AMZN' && c.days === 20) ?? data.cells[0];
  choices($('days'), 'days', days.map((d) => [String(d), `${d} days`]), String(first.days), (value) => choose(data.cells.find((c) => c.name === chosen.name && c.days === Number(value))));
  choose(first);
}

load('data.json').then(show).catch(() => {
  $('problem').hidden = false;
  for (const id of ['finding', 'ranges', 'test']) $(id).classList.add('failed');
});

// ---- The map, drawn by the dashboard's own files, unchanged: world_map.js moves the finished drawing from map.json ----
const css = getComputedStyle(document.documentElement);
const color = (name) => css.getPropertyValue(`--${name}`).trim();
const COLORS = Object.fromEntries(Object.entries({ container: 'ship-container', tanker: 'ship-tanker', dry_bulk: 'ship-bulk', other: 'ship-other', conflict: 'alarm', route: 'sodium', land: 'land', coast: 'edge' }).map(([key, name]) => [key, color(name)]));
const [WEST, WIDE, NORTH, SOUTH] = [-180, 360, -80, 58]; // the drawing's own field, in degrees, south is positive

// The drawing gets a field with the shape of its place on the page, with more sea around it. A narrow screen starts closer in.
function field() {
  const box = $('map'), style = getComputedStyle(box);
  const shape = parseFloat(style.minHeight) / box.clientWidth;
  const w = Number(style.getPropertyValue('--degrees')), h = w * shape, whole = WIDE * shape;
  const y = h >= SOUTH - NORTH ? SOUTH - h : (NORTH + SOUTH - h) / 2;
  const top = Math.min(y, Math.max(y + h - whole, (NORTH + SOUTH - whole) / 2));
  return { box: `viewBox="${WEST} ${top} ${WIDE} ${whole}"`, view: { x: Number(style.getPropertyValue('--west')), y, w, open: null } };
}

function list(caption, rows) {
  return make('table', {}, make('caption', { textContent: caption }),
    make('tbody', {}, ...rows.map(([name, value]) => place(make('tr', {}, make('th', { scope: 'row', textContent: name }),
      make('td', { textContent: value })), { share: value === 'nearly all' ? 1 : value.startsWith('under') ? 0.03 : Number(value.replace(/\D/g, '')) / 100 }))));
}

// The map gives its places to the keyboard. This does the same for the routes: one Tab stop, arrow keys, Enter for the card.
function routeKeys(map, details) {
  const svg = map.querySelector('svg'), hits = [...map.querySelectorAll('.hit')];
  const seen = (mark) => {
    const a = mark.getBoundingClientRect(), b = svg.getBoundingClientRect(), x = a.x + a.width / 2, y = a.y + a.height / 2;
    return x > b.left && x < b.right && y > b.top && y < b.bottom;
  };
  const go = (hit) => {
    for (const other of hits) other.tabIndex = other === hit ? 0 : -1;
    hit.focus({ preventScroll: true });
  };
  hits.forEach((hit, i) => {
    hit.setAttribute('role', 'button');
    hit.setAttribute('aria-label', `Sea route, largest flow: ${details[hit.dataset.id].rows[0][0]}`);
    hit.tabIndex = i ? -1 : 0;
    hit.addEventListener('focus', () => { if (!seen(hit)) { const near = hits.find(seen); if (near) go(near); } });
    hit.addEventListener('keydown', (event) => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (step) {
        for (let k = 1; k < hits.length; k++) { // the next one inside the view
          const next = hits[(i + step * k + hits.length * k) % hits.length];
          if (seen(next)) { go(next); break; }
        }
      } else if (event.key === 'Enter' || event.key === ' ') {
        const box = hit.getBoundingClientRect();
        hit.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: box.x + box.width / 2, clientY: box.y + box.height / 2 }));
      } else return;
      event.preventDefault();
    });
  });
  const places = [...map.querySelectorAll('.place')];
  let opener; // the route whose card is open
  map.addEventListener('focusin', ({ target }) => { // the map's own first place may lie outside the view
    if (!target.matches('.place')) return;
    opener = null;
    if (seen(target)) return;
    const near = places.filter(seen).sort((a, b) => a.getBoundingClientRect().x - b.getBoundingClientRect().x)[0];
    if (!near) return;
    target.tabIndex = -1;
    near.tabIndex = 0;
    near.focus({ preventScroll: true });
  });
  const back = () => { // from the close button, which is gone now
    if (opener) opener.focus({ preventScroll: true });
    else map.querySelector('.card').hidden = true; // the focus is on its place again, which would show the card once more
  };
  map.addEventListener('click', ({ target }) => { target.matches('[aria-label="Close"]') ? back() : (opener = target.closest('.hit')); });
  map.addEventListener('keydown', ({ target, key }) => { if (key === 'Escape' && target.matches('[aria-label="Close"]')) back(); });
  map.querySelector('.help').append(' The routes come before the places and take the same arrows and Enter.');
}

function supplyChain(data, moveable, { start }) {
  const host = $('map').attachShadow({ mode: 'open' }); // keeps the map's styles away from the page
  host.append(...['world_map.css', 'map_night.css'].map((href) => make('link', { rel: 'stylesheet', href })));
  const button = $('lights'), narrow = matchMedia('(max-width: 56rem)');
  let stop, lights, open = !narrow.matches, paused = false;
  const moving = () => !paused && !calm.matches;
  const render = (kindle) => {
    const chosen = data.commodities[$('commodity').selectedIndex], { box, view } = field();
    stop?.();
    lights?.stop();
    host.mapView ??= view;
    const svg = chosen.svg.replace('LAND', data.land).replace(/viewBox="[^"]*"/, box)
      .replace(/(class="route( conflict)?" stroke-width=")([\d.]+)/g, (_, before, conflict, width) => before + Math.max(conflict ? 2.2 : 0.9, width * 0.42).toFixed(1)); // thinner, as a trail of light, but a conflict stays easy to see
    stop = moveable({ data: { svg, details: chosen.details, colors: COLORS }, parentElement: host });
    const map = host.querySelector('.map'), key = map.querySelector('.key');
    key.lastElementChild.remove(); // reported strikes, which this page leaves out
    key.append(make('li', { className: 'moving' }, make('i'), make('span', { textContent: 'Moving light: the way the largest flow goes. Modelled, not a real ship' })));
    const signs = make('details', { open }, make('summary', {}, 'What the signs mean', make('small', { textContent: 'The moving lights are modelled, not real ships' })), key, map.querySelector('.help'));
    signs.addEventListener('toggle', () => { open = signs.open; });
    map.append(signs);
    const card = map.querySelector('.card');
    new MutationObserver(() => { // on a wide screen the card lies over the map: move it up until it ends inside the window
      card.style.translate = '';
      const { top, bottom } = card.getBoundingClientRect(), over = Math.min(bottom + 16 - innerHeight, top - 16);
      if (!narrow.matches && over > 0) card.style.translate = `0 ${-over}px`;
    }).observe(card, { childList: true });
    const reveal = ({ target, key: pressed }) => { // on a narrow screen the card opens below the map, perhaps out of sight
      if (narrow.matches && [undefined, 'Enter', ' '].includes(pressed) && target.closest('.place, .hit') && !card.hidden) card.scrollIntoView({ block: 'nearest', behavior: calm.matches ? 'auto' : 'smooth' });
    };
    map.addEventListener('click', reveal);
    map.addEventListener('keyup', reveal);
    routeKeys(map, chosen.details);
    const conflicts = new Map([...map.querySelectorAll('.routes .conflict')].map((route) => [route.getAttribute('d'), route.getAttribute('stroke-width')]));
    for (const route of map.querySelectorAll('.routes .route:not(.conflict)')) { // where all of it is in conflict, only the dashes show
      if (Number(conflicts.get(route.getAttribute('d'))) >= Number(route.getAttribute('stroke-width'))) route.remove();
    }
    if (kindle && !calm.matches) {
      for (const route of map.querySelectorAll('.route')) place(route, { at: (parseFloat(route.getAttribute('d').slice(1)) - WEST) / WIDE });
      map.classList.add('kindle');
    }
    lights = start(map.querySelector('svg'), [...map.querySelectorAll('.hit')].map((hit, i) => ({ d: hit.getAttribute('d'), way: chosen.ways[i] })), color('lamp'), moving);
    $('flow-title').textContent = `${chosen.name}, ${chosen.year}`;
    $('flow').textContent = `Of the imports followed, ${chosen.by_sea} have a sea route here, and ${chosen.in_conflict} are on a route that passes a named conflict. The lines drawn are ${chosen.drawn} of what goes by sea.`;
    $('lists').replaceChildren(list('Main exporters', chosen.exporters), list('Main importers', chosen.importers), list('Straits passed, share of sea trade', chosen.straits));
  };
  $('commodity').replaceChildren(...data.commodities.map(({ name }) => make('option', { textContent: name })));
  $('commodity').disabled = false;
  $('commodity').addEventListener('change', () => render(true));

  const steady = () => { button.hidden = calm.matches; $('map').classList.toggle('still', !moving()); lights?.update(); };
  button.addEventListener('click', () => {
    paused = !paused;
    button.textContent = paused ? 'Move lights' : 'Pause lights';
    steady();
  });
  calm.addEventListener('change', steady);

  document.addEventListener('keydown', ({ key }) => { // the map hears Esc only from a place, not from a route or the page
    if (key !== 'Escape') return;
    host.querySelector('.card.fixed:not([hidden]) button')?.click();
    host.querySelector('.card').hidden = true;
  });

  let wide = innerWidth;
  addEventListener('resize', () => { // a phone's address bar changes only the height
    if (innerWidth === wide) return;
    wide = innerWidth;
    host.mapView = undefined;
    render(false);
  });
  $('map-as-of').textContent = ` up to ${day(data.as_of)}`;
  $('conflicts').append(...data.conflicts.map(({ name, since, places, sources }) => make('li', {}, make('h3', { textContent: name }),
    make('p', { className: 'since', textContent: `Since ${day(since)}` }), make('p', { textContent: places.join(', ') }),
    make('p', { className: 'links' }, ...sources.map((href, i) => {
      const link = make('a', { href, textContent: `Source ${i + 1}`, rel: 'noopener noreferrer' });
      link.setAttribute('aria-label', `${name}, source ${i + 1}: ${new URL(href).hostname}`);
      return link;
    })))));
  // both style sheets must be there before the drawing is measured
  return Promise.all([...host.querySelectorAll('link')].map((link) => new Promise((done) => { link.onload = link.onerror = done; }))).then(() => {
    render(true);
    steady();
    $('map').classList.add('ready');
  });
}

Promise.all([load('map.json'), import('./world_map.js'), import('./lights.js')])
  .then(([data, map, lights]) => supplyChain(data, map.default, lights)).catch(() => {
    $('map-problem').hidden = false;
    $('helm').hidden = true;
    for (const id of ['chain', 'conflict-list']) $(id).hidden = true;
  });
