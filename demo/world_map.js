// Moves the map, and shows the card of a place. It gets finished SVG from world_map.py, where all texts are escaped,
// and the cards as data, which are only ever written with textContent.
const LEAST = 6; // degrees of longitude in view when zoomed in all the way

const make = (name, text, parent) => {
  const element = document.createElement(name);
  if (text !== undefined) element.textContent = text;
  parent?.append(element);
  return element;
};

const KEY = [
  ['<circle r="8" class="container"/><text class="letter">C</text>', "Port, mostly container ships"],
  ['<circle r="8" class="tanker"/><text class="letter">T</text>', "mostly tankers"],
  ['<circle r="8" class="dry_bulk"/><text class="letter">B</text>', "mostly dry bulk ships"],
  ['<circle r="8" class="other"/><text class="letter">G</text>', "G general cargo, V vehicles, ? unknown"],
  ['<path d="M0-9L9 0L0 9L-9 0Z" fill="none" stroke="currentColor" stroke-width="1.5"/>', "Strait or canal, same colours"],
  ['<path d="M-10 0H10" class="route" stroke-width="5"/>', "Modelled sea route"],
  ['<path d="M-10 0H10" class="route" stroke-width="5"/><path d="M-10 0H10" class="route conflict" stroke-width="5"/>', "Route passes a named conflict"],
  ['<circle r="8" fill="none" stroke="var(--conflict)" stroke-width="2.5"/>', "Named conflict here"],
  ['<text class="badge" x="-8" y="5">!!</text>', "News reports of force: ! raised, !! high"],
  ['<path class="strike" d="M-4-4L4 4M-4 4L4-4"/>', "News reports of strikes, not confirmed"],
];

export default function ({ data, parentElement }) {
  const root = make("div");
  root.className = "map";
  for (const [name, color] of Object.entries(data.colors)) root.style.setProperty(`--${name}`, color);
  root.innerHTML = data.svg;
  const svg = root.firstElementChild;
  const world = svg.viewBox.baseVal;
  const [left, top, width, height] = [world.x, world.y, world.width, world.height];
  // The view and the open card survive a new choice in the filters, which draws the map again.
  const view = (parentElement.mapView ??= { x: left, y: top, w: width, open: null });
  const marks = [...svg.querySelectorAll(".mark")];
  const places = marks.filter((mark) => mark.matches(".place"));
  places.sort((a, b) => a.transform.baseVal[0].matrix.e - b.transform.baseVal[0].matrix.e); // west to east
  const known = new Map(places.map((place) => [place.dataset.id, place]));

  const card = make("div", undefined, root);
  card.className = "card";
  card.hidden = true;
  card.setAttribute("role", "status");

  const place = () => {
    const h = (view.w * height) / width;
    view.x = Math.min(Math.max(view.x, left), left + width - view.w);
    view.y = Math.min(Math.max(view.y, top), top + height - h);
    svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${h}`);
    const unit = view.w / (svg.clientWidth || 1000); // degrees per pixel
    for (const mark of marks) mark.firstElementChild.setAttribute("transform", `scale(${unit})`);
  };
  const zoom = (factor, x = view.x + view.w / 2, y = view.y + (view.w * height) / width / 2) => {
    const w = Math.min(width, Math.max(LEAST, view.w * factor));
    view.x = x - ((x - view.x) * w) / view.w;
    view.y = y - ((y - view.y) * w) / view.w;
    view.w = w;
    place();
    if (!view.open) hide();
  };
  const at = (event) => {
    const box = svg.getBoundingClientRect();
    const unit = view.w / box.width;
    return [view.x + (event.clientX - box.x) * unit, view.y + (event.clientY - box.y) * unit];
  };

  const hide = () => { card.hidden = true; };
  const close = () => {
    known.get(view.open)?.classList.remove("pinned");
    view.open = null;
    hide();
  };
  const show = (id, x, y, fixed) => {
    const detail = data.details[id];
    if (!detail) return hide();
    card.replaceChildren();
    card.classList.toggle("fixed", fixed);
    make("h3", detail.title, card);
    for (const text of detail.texts ?? []) make("p", text, card);
    if (detail.rows?.length) {
      const table = make("table", undefined, card);
      for (const [name, ...values] of detail.rows) {
        const row = make("tr", undefined, table);
        make("th", name, row).scope = "row";
        for (const value of values) make("td", value, row);
      }
    }
    for (const text of detail.notes ?? []) make("p", text, card);
    if (/^https?:\/\//.test(detail.url ?? "")) {
      const link = make("a", "Read the article", card);
      link.href = detail.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
    if (fixed) {
      const button = make("button", "×", card);
      button.setAttribute("aria-label", "Close");
      button.onclick = () => { const from = known.get(view.open); close(); from?.focus(); };
    }
    card.hidden = false;
    const room = root.clientWidth - card.offsetWidth;
    card.style.left = `${Math.max(0, Math.min(x + 16 > room ? x - card.offsetWidth - 16 : x + 16, room))}px`;
    card.style.top = `${Math.max(0, Math.min(y - 20, svg.clientHeight - card.offsetHeight))}px`;
  };
  const beside = (mark, fixed) => {
    const box = mark.getBoundingClientRect(), outer = root.getBoundingClientRect();
    show(mark.dataset.id, box.x + box.width / 2 - outer.x, box.y + box.height / 2 - outer.y, fixed);
  };
  const pin = (mark) => {
    close();
    view.open = mark.dataset.id;
    mark.classList.add("pinned");
    beside(mark, true);
  };

  let drag = null;
  svg.onpointerdown = (event) => { if (event.button === 0) drag = { x: event.clientX, y: event.clientY, from: { ...view }, moved: false }; };
  svg.onpointermove = (event) => {
    if (drag && event.buttons) {
      const [dx, dy] = [event.clientX - drag.x, event.clientY - drag.y];
      if (!drag.moved && Math.hypot(dx, dy) < 5) return;
      if (!drag.moved) { svg.setPointerCapture(event.pointerId); svg.classList.add("dragging"); close(); }
      drag.moved = true;
      const unit = view.w / svg.clientWidth;
      view.x = drag.from.x - dx * unit;
      view.y = drag.from.y - dy * unit;
      place();
    } else if (!view.open) {
      const over = event.target.closest("[data-id]");
      const outer = root.getBoundingClientRect();
      over ? show(over.dataset.id, event.clientX - outer.x, event.clientY - outer.y, false) : hide();
    }
  };
  svg.onpointerup = svg.onpointercancel = () => { svg.classList.remove("dragging"); };
  svg.onpointerleave = () => { if (!view.open) hide(); };
  svg.onclick = (event) => {
    const moved = drag?.moved;
    drag = null;
    if (moved) return;
    const mark = event.target.closest("[data-id]");
    if (!mark?.dataset.id) return close();
    if (mark.matches(".mark")) return pin(mark);
    const outer = root.getBoundingClientRect();
    close();
    view.open = mark.dataset.id;
    show(view.open, event.clientX - outer.x, event.clientY - outer.y, true);
  };
  svg.ondblclick = (event) => { event.preventDefault(); close(); zoom(0.5, ...at(event)); };
  svg.addEventListener("wheel", (event) => {
    if (!event.ctrlKey && !event.metaKey) return; // plain scrolling moves the page
    event.preventDefault();
    zoom(Math.exp(event.deltaY * 0.01), ...at(event));
  }, { passive: false });

  // One stop for the Tab key; the arrow keys go on from place to place.
  const go = (next) => {
    for (const other of places) other.tabIndex = -1;
    next.tabIndex = 0;
    const { e, f } = next.transform.baseVal[0].matrix;
    const h = (view.w * height) / width;
    if (e < view.x || e > view.x + view.w || f < view.y || f > view.y + h) { view.x = e - view.w / 2; view.y = f - h / 2; place(); }
    next.focus({ preventScroll: true });
  };
  if (places.length) places[0].tabIndex = 0;
  for (const mark of places) {
    mark.onfocus = () => { if (!view.open && mark.matches(":focus-visible")) beside(mark, false); };
    mark.onblur = () => { if (!view.open) hide(); };
  }
  root.onkeydown = (event) => {
    const mark = event.target.closest(".place"), step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (event.key === "Escape") { const from = known.get(view.open); close(); from?.focus(); }
    else if (!mark) return;
    else if (step) { close(); go(places[(places.indexOf(mark) + step + places.length) % places.length]); }
    else if (event.key === "Enter" || event.key === " ") pin(mark);
    else if (event.key === "+" || event.key === "=" || event.key === "-") {
      const { e, f } = mark.transform.baseVal[0].matrix;
      close();
      zoom(event.key === "-" ? 2 : 0.5, e, f);
    } else return;
    event.preventDefault();
  };

  const buttons = make("div");
  buttons.className = "buttons";
  svg.before(buttons);
  for (const [sign, label, action] of [
    ["+", "Zoom in", () => zoom(0.5)],
    ["−", "Zoom out", () => zoom(2)],
    ["⟲", "Show the whole world", () => { Object.assign(view, { x: left, y: top, w: width }); close(); place(); }],
  ]) {
    const button = make("button", sign, buttons);
    button.title = label;
    button.setAttribute("aria-label", label);
    button.onclick = action;
  }
  make("p", "Drag to move. Zoom with the buttons, a double click, or Ctrl or ⌘ and the wheel. By keyboard: Tab to the first place, arrows to go from west to east, Enter to keep its card open, + and − to zoom, Esc to close.", root).className = "help";
  const key = make("ul", undefined, root);
  key.className = "key";
  key.setAttribute("aria-label", "Legend");
  for (const [sign, label] of KEY) {
    const item = make("li", undefined, key);
    item.innerHTML = `<svg viewBox="-11 -11 22 22" aria-hidden="true">${sign}</svg>`; // from the list above, no data
    make("span", label, item);
  }

  parentElement.querySelector(".map")?.remove(); // the one before; Streamlit's own style element stays
  parentElement.append(root);
  const watch = new ResizeObserver(place);
  watch.observe(svg);
  place();
  const open = known.get(view.open);
  open ? pin(open) : (view.open = null);
  return () => watch.disconnect();
}
