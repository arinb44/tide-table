// Small lights that move over the map along the modelled routes, so that a reader sees which way the goods go.
// The map file has no directions, but it lists the stretches in the order in which the largest flow on each one passes them.
const SPEED = 5; // degrees a second

const key = ([x, y]) => `${x} ${y}`;

// The stretches as directed lanes. A stretch whose direction cannot be told from its neighbours is left out.
export function lanes(stretches) {
  const found = stretches.map(({ d, flow }) => {
    const points = d.split(/[ML]/).filter(Boolean).map((pair) => pair.trim().split(/\s+/).map(Number));
    return { points, flow, ends: [key(points[0]), key(points.at(-1))] };
  });
  const shared = (a, b) => (a && b && a.flow === b.flow ? a.ends.find((end) => b.ends.includes(end)) : undefined);
  return found.flatMap((lane, i) => {
    const to = shared(lane, found[i + 1]), from = shared(found[i - 1], lane);
    if (to === undefined && from === undefined) return [];
    const forward = to !== undefined ? lane.ends[1] === to : lane.ends[0] === from;
    const points = forward ? lane.points : [...lane.points].reverse();
    const parts = []; // two parts where a stretch crosses the date line, else one
    for (let at = 0; at + 1 < points.length; at += 2) parts.push([points[at], points[at + 1]]);
    const lengths = parts.map(([a, b]) => Math.hypot(b[0] - a[0], b[1] - a[1]));
    return [{ parts, lengths, length: lengths.reduce((sum, l) => sum + l, 0), from: key(points[0]), to: key(points.at(-1)) }];
  });
}

const place = (lane, gone) => {
  for (const [i, [a, b]] of lane.parts.entries()) {
    if (gone <= lane.lengths[i] || i === lane.parts.length - 1) {
      const part = Math.min(1, gone / (lane.lengths[i] || 1));
      return [a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part];
    }
    gone -= lane.lengths[i];
  }
};

// Starts the lights over `svg` and returns what stops them. `moving()` says whether they may move now.
export function start(svg, stretches, color, moving) {
  const directed = lanes(stretches);
  const canvas = document.createElement('canvas');
  canvas.className = 'lights';
  canvas.setAttribute('aria-hidden', 'true');
  svg.after(canvas);
  const pen = canvas.getContext('2d');
  const next = new Map();
  for (const lane of directed) next.set(lane.from, [...(next.get(lane.from) ?? []), lane]);
  const total = directed.reduce((sum, lane) => sum + lane.length, 0);
  const anywhere = () => {
    let at = Math.random() * total;
    const lane = directed.find((one) => (at -= one.length) < 0) ?? directed[0];
    return { lane, gone: Math.random() * lane.length, age: 0, life: 6 + Math.random() * 14 };
  };
  const ships = directed.length ? Array.from({ length: Math.min(70, Math.round(total / 14)) }, anywhere) : [];

  const glow = document.createElement('canvas');
  glow.width = glow.height = 48;
  const soft = glow.getContext('2d');
  const fade = soft.createRadialGradient(24, 24, 0, 24, 24, 24);
  fade.addColorStop(0, color); fade.addColorStop(0.16, color); fade.addColorStop(0.2, `${color}66`); fade.addColorStop(1, `${color}00`);
  soft.fillStyle = fade;
  soft.fillRect(0, 0, 48, 48);

  let width = 0, frame = 0, last = 0, seen = true;
  const fit = () => {
    const dense = Math.min(2, devicePixelRatio || 1);
    width = svg.clientWidth;
    canvas.width = width * dense;
    canvas.height = svg.clientHeight * dense;
    pen.setTransform(dense, 0, 0, dense, 0, 0);
  };
  const draw = (now) => {
    frame = requestAnimationFrame(draw);
    if (now - last < 30) return; // about 30 pictures a second are enough at this speed
    const passed = Math.min(0.1, (now - last) / 1000);
    last = now;
    const view = svg.viewBox.baseVal, scale = width / view.width;
    pen.clearRect(0, 0, width, svg.clientHeight);
    for (const ship of ships) {
      ship.gone += SPEED * passed;
      ship.age += passed;
      while (ship.gone > ship.lane.length) {
        const ways = next.get(ship.lane.to);
        if (!ways || ship.age > ship.life) { Object.assign(ship, anywhere()); break; }
        ship.gone -= ship.lane.length;
        ship.lane = ways[Math.floor(Math.random() * ways.length)];
      }
      const [x, y] = place(ship.lane, ship.gone);
      pen.globalAlpha = Math.min(1, ship.age * 1.5);
      pen.drawImage(glow, (x - view.x) * scale - 8, (y - view.y) * scale - 8, 16, 16);
    }
  };
  const update = () => {
    cancelAnimationFrame(frame);
    if (seen && !document.hidden && moving()) { last = performance.now(); frame = requestAnimationFrame(draw); }
  };
  const size = new ResizeObserver(fit);
  size.observe(svg);
  const sight = new IntersectionObserver(([entry]) => { seen = entry.isIntersecting; update(); });
  sight.observe(canvas);
  document.addEventListener('visibilitychange', update);
  fit();
  update();
  return {
    update,
    stop() {
      cancelAnimationFrame(frame);
      size.disconnect();
      sight.disconnect();
      document.removeEventListener('visibilitychange', update);
      canvas.remove();
    },
  };
}
