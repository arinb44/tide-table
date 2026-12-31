# Design spec: Tide Table demo

This document describes the public demo page in `demo/`: how it looks, how it behaves and what is still open. Values were read from the code and measured in Chrome 159 on 30 December 2026.

## 1. Overview

Tide Table follows goods at sea and calculates likely price ranges for stocks. The demo is one static page that shows a snapshot of the results.

| | |
|---|---|
| Readers | Portfolio visitors, such as recruiters and engineers; curious people without a finance background |
| First job | Show in about a minute what was built and how honestly it was tested |
| Second job | Let a reader explore price ranges and sea routes without finance terms |
| Content | 13 stocks and 4 industries at 3 time spans (51 cells), 11 commodities, 5 named conflicts |
| Technique | Plain HTML, CSS and JavaScript; no framework, no build step, no other hosts |

## 2. Design rationale

- **The map comes first.** It shows what the project follows. The opening text gives the main finding, above the map on a wide screen and below it on a narrow one.
- **The finding is large.** "The model never beat 'no change' clearly enough to be trusted" also has its own section with 51 lamps. A lamp lights only where the model clearly did better. None is lit.
- **Light means information.** The design is called "night harbour": water and shore are dark, and lamp colours mark routes, ranges, links and choices.
- **Width means uncertainty.** A range is drawn as a beam that widens with time.
- **No red and green for up and down.** The page gives a range, not a direction. The alarm colour belongs to named conflicts only.
- **Motion explains.** Moving lights show which way goods go. The legend says that they are modelled, not real ships.

## 3. Visual foundations

### Colour

There is one dark mode. All colours are tokens in `demo/tokens.css`. Contrast ratios follow the WCAG formula. Text needs 4.5:1, or 3:1 when large; control edges and chart marks need 3:1.

The water behind the map is a gradient. Its lightest measured colour equals `--sea-moon`, so that is the hardest water to read on.

| Token | Hex | Use | Contrast and background |
|---|---|---|---|
| `--sea` | `#07161d` | Page, controls | Background |
| `--sea-deep` | `#040e13` | Lamps, test, footer | Background |
| `--sea-lit` | `#0f2934` | Map cards, hover, gradient | Background |
| `--sea-moon` | `#17404f` | Lightest water on the map | Background |
| `--land` | `#050f14` | Land | 1.74 on `--sea-moon`; decorative |
| `--coast` | `#4d7280` | Coastline, glass of a lamp | 3.72 on `--land`; 2.14 on `--sea-moon` |
| `--line` | `#2a4450` | Quiet rules | 1.79 on `--sea`; decorative |
| `--edge` | `#6d8a95` | Edges of controls and lamps | 5.01 on `--sea`; 5.31 on `--sea-deep` |
| `--moon` | `#edf1ec` | Main text | 16.11 on `--sea`; 17.07 on `--sea-deep`; 13.26 on `--sea-lit` |
| `--haze` | `#a9bdc2` | Second text | 9.41 on `--sea`; 9.97 on `--sea-deep` |
| `--sodium` | `#ffb65c` | Links, focus, routes, the choice | 10.60 on `--sea`; 5.67 as a route on `--sea-moon` |
| `--lamp` | `#ffe8c0` | Ranges, dots, moving lights | 15.38 on `--sea`; 16.29 on `--sea-deep` |
| `--lamp-off` | `#16272e` | Glass of an unlit lamp | 1.27 on `--sea-deep`; the `--edge` rim carries the shape |
| `--on-light` | `#14100a` | Text on lit surfaces | 10.92 on `--sodium`; 15.84 on `--lamp` |
| `--ship-container` | `#86c9ef` | Container ships | 6.17 on `--sea-moon` |
| `--ship-tanker` | `#dea0dc` | Tankers | 5.40 on `--sea-moon` |
| `--ship-bulk` | `#74d0b2` | Dry bulk ships | 6.06 on `--sea-moon` |
| `--ship-other` | `#b4bec0` | Other ships | 5.88 on `--sea-moon` |
| `--alarm` | `#ff4770` | Conflict routes and rings | 5.60 on `--sea`; 3.02 as a route on `--sea-moon` |
| `--alarm-text` | `#ff93a8` | Conflict names and news signs | 9.21 on `--land`; 5.31 on `--sea-moon` |

The figures "as a route" include the 92% opacity of the route layer, but not its glow. `--beam-near`, `--beam-mid`, `--beam-far`, `--glow` and `--shadow` are for light and shade only.

### Typography

The typeface is Overpass: one variable font file (weights 300 to 800), served with the page under the SIL Open Font License.

| Token | Size | Use |
|---|---|---|
| `--title-l` | 34 to 72 px | Page title, finding |
| `--title-m` | 30 to 48 px | Section titles |
| `--text-xl` | 24 px | Site name, commodity, chosen name |
| `--text-l` | 18 to 22 px | Small headings |
| `--text-m` | 17 px | Body |
| `--text-s` | 15 px | Notes, tables, map cards |
| `--text-xs` | 13 px | Company names |

Body line height is 1.55, title line height 1.06. Weights are 400 for text, 600 for emphasis and 700 for titles. Map labels are 11 px and the letters inside ports are 9 px.

### Spacing, grid and layout

| Token | Value |
|---|---|
| `--space-0` to `--space-4` | 2, 4, 8, 12, 16 px |
| `--space-5` to `--space-8` | 24, 32, 48, 72 px |
| `--space-9`, between sections | 72 to 136 px |
| `--gutter`, page edge | 20 to 64 px |
| `--page`, greatest width | 1920 px |
| `--measure`, greatest text width | 608 px |
| `--touch`, touch target | 44 px |
| `--radius` | 6 px |

On wide screens most sections have two columns: ranges 1.25 to 1, lamps 1.5 to 1, test 1 to 1.7. At 896 px and below they become one column.

In the wide opening, title and introduction (up to 688 px wide) are on the left. The menu, the pause button and the line "A snapshot … Not live, and not advice" are on the right. The map fills the whole section. Its height is the larger of the screen height minus 72 px and 38.4% of the width plus 336 px, which leaves open sea for the text. The zoom and reset buttons end 16 px above the bottom of the map or of the first screen, whichever comes first, but never start less than 320 px from the top.

### Map marks

| Mark | Meaning |
|---|---|
| Circle | Port; the size is a class, not an exact figure |
| Diamond | Strait or canal |
| Colour and letter | Main type of ship: C container, T tanker, B dry bulk, G general cargo, V vehicles, ? unknown |
| Lamp-coloured line | Modelled sea route; at least 0.9 px wide |
| Pink-red line | Route that passes a named conflict; solid, at least 2.2 px wide |
| Pink-red ring | Named conflict at this place |
| ! or !! | News reports of force, raised or high |
| Small moving light | Direction of the largest flow; modelled |

## 4. Page sections

### Harbour (map)

The reader chooses one of 11 commodities; crude oil comes first. Routes appear from west to east, and small lights travel along them. "Pause lights" stops them and becomes "Move lights". The map can be dragged and zoomed.

| State | Behaviour |
|---|---|
| Hover | A place gets a light rim and a card; a route gets a wide, faint highlight and a card |
| Focus | A place gets a 4 px lamp-coloured rim and its card |
| Selected | Click or Enter keeps the card open; Esc or the close button closes it |
| Loading | The shore is visible at once; the menu is disabled and says "Loading the routes…" |
| Error | A message asks to reload; menu, commodity text and conflict list are hidden |
| No JavaScript | Shore, title and finding stay; a note links to the README |
| Reduced motion | No moving lights and no pause button; routes appear at once |

### Commodity in words

A text and three lists describe the chosen trade. A line under each row shows its share. On a phone the lists scroll sideways. The section is hidden on a map error or without JavaScript.

### Finding (51 lamps)

One lamp stands for each cell: 17 names by 3 time spans. When the board comes into view, each lamp flickers once and goes out; with reduced motion it does not. If the results fail to load, the headline stays and the board is hidden.

### Ranges and record

The table has 51 buttons. All bars share one scale, and the last price is always at the same place. One choice updates the beam, the sentence, the yearly bars and the record.

| State | Behaviour |
|---|---|
| Start | Amazon, 20 days |
| Hover | Cell background becomes `--sea-lit` |
| Focus | 2 px lamp-coloured outline inside the cell |
| Selected | Cell filled with `--sodium`, dark text, `aria-pressed="true"` |
| Phone | One time span at a time; the beam stays at the top; "See its record" jumps down |
| Loading | No indicator: the headings show before the results arrive |
| Error | Lamps, ranges and test give way to one message; the map still works |
| No JavaScript | Hidden |
| Reduced motion | The new range appears at once |

In the yearly bars a dashed line marks the 80% goal. Paler bars have fewer than 200 forecast days. A bar below 25% is too short for its number, so the number stands above it. No bar in the current snapshot is that low (the lowest is 43%); the rule was checked with test values.

### Test against the goal

Each dot is one name, placed by how often the outcome fell inside its range. A line marks 80%. The reader switches between "Before 2026" and "Since 2026, kept aside", and the dots move to their new places, or change at once with reduced motion. The cell chosen in the table is ringed. On a results error or without JavaScript the section is hidden.

### Conflicts, method, footer

Five conflicts have a date, places and source links. The method is four steps, and the footer credits the sources. On hover, links get lighter with a thicker underline. The conflict list needs the map file and JavaScript; method and footer always show.

## 5. Components and tokens

| Component | Selector or function | Where |
|---|---|---|
| Top bar; controls; opening text | `.bar`; `.helm`; `.lede`, `.stamp` | `index.html`, `demo.css` |
| Map, zoom buttons, card, legend | `.map`, `.buttons`, `.card`, `.key` | `world_map.js`, `world_map.css`, `map_night.css` |
| Moving lights | `start()`, `lanes()` | `lights.js` |
| Lists with share lines | `.lists`, `list()` | `demo.js`, `demo.css` |
| Lamps | `.lamp`, `.board`, `board()` | `demo.js`, `demo.css` |
| Range table | `#matrix`, `matrix()` | `demo.js`, `demo.css` |
| Beam | `#beam`, `beam()` | `demo.js`, `demo.css` |
| Button group | `.choice`, `choices()` | `demo.js`, `demo.css` |
| Yearly bars; dot strips | `.years`, `chart()`; `.strips`, `strips()` | `demo.js`, `demo.css` |

Tokens for colour, type, space, radius and motion are in `tokens.css`. Motion uses `--quick` (160 ms), `--slow` (700 ms) and one easing curve. Sizes used by one component only are written beside it.

## 6. Accessibility and responsiveness

The target is WCAG 2.2 level AA. These checks were made; they are not a full audit.

| Check | Result |
|---|---|
| Sideways overflow at 375, 768, 1280 and 1920 px | None |
| Console errors, requests to other hosts | None at the four widths |
| Snapshot line on the water behind it | 7.28:1 or more at the four widths |
| Touch targets at 375 and 768 px | Every link, button, menu and summary is at least 44 by 44 px; map ports are smaller |
| Map buttons on wide screens | 36 by 36 px; inside the first screen at five sizes from 897 by 900 to 1920 by 1080 px, including 1280 by 600 px |
| Map ports at 375 px | About 13 to 40 px across; zooming spreads them apart |
| Focus on a phone | All 17 cells of the shown time span stayed clear of the pinned beam |
| Visible focus | 2 px outline on the controls checked with Tab; thicker rim on map places |
| Reduced motion | No running animation and no moving lights |
| Percentages in the yearly bars | At least 4.5:1, also on the paler bars |

Other support: a "Skip the map" link, labels that describe the charts in words, and live text for changes. The map's places are one Tab stop: arrow keys go from place to place, Enter keeps a card open, + and − zoom, Esc closes.

| Width | Layout | Map at the start |
|---|---|---|
| Above 896 px | Two columns, legend open | Whole world |
| 641 to 896 px | One column, legend closed | 250 degrees wide |
| Up to 640 px | Phone: one time span, pinned beam, "Code" as the only menu link | 130 degrees wide |

The beam is not pinned on a phone screen up to 544 px high.

## 7. Files

| File in `demo/` | Purpose |
|---|---|
| `index.html` | Text and structure |
| `tokens.css` | Design tokens |
| `demo.css` | Page styles |
| `demo.js` | Tables, charts, map setup, states |
| `lights.js` | Moving lights |
| `map_night.css` | Night look of the map |
| `world_map.js`, `world_map.css` | Map code shared with the dashboard; not changed for this design |
| `coast.svg` | Shore shown while the map loads |
| `overpass.woff2`, `overpass-OFL.txt` | Font and licence |
| `data.json`, `map.json` | Snapshot of results and map |
| `export.py` | Writes the snapshot and copies the files |

Without the two data files, the page and the font licence are about 142 KB. `map.json` is about 1.2 MB before compression.

## 8. Decision log

| Decision | Reason |
|---|---|
| Night harbour | Three directions were compared; the project owner chose this one |
| Conflict routes got their own colour, a solid line and a 2.2 px minimum | They were hard to tell from normal routes |
| A second, lighter alarm colour for text | On the lightest water the line colour reaches only 3.39:1, too little for small text |
| Numbers of very low bars stand above the bar | Dark text would fall outside the bar |
| Snapshot line moved below the controls, more sea above the coast | The line ran over the coast and was hard to read there |
| Map buttons placed by the height of the screen as well as of the map | The reset button was partly below the first screen at 1280 by 800 px |
| Map code of the dashboard left unchanged | One map serves both; `map_night.css` changes only its look |

## 9. Known issues and next steps

**Not tested**

- Only Chrome was used. Safari, Firefox, real phones and screen readers are untested.
- `export.py` was not run after the redesign. Its copy list names the new files, but only a full export can confirm it.

**Known issues**

- An open map card covers most of a phone map: 52% to 80% of it at 375 by 812 px, depending on the place.
- The directions of the lights depend on the order in which `export.py` writes the route stretches. If that order changes, lights may go the wrong way without an error.
- `coast.svg` is a static copy of the coastline. It must be replaced by hand if the map's coastline changes.
- On the lightest water the coastline has only 2.14:1, and a conflict route 3.02:1, just above the 3:1 limit.
- Conflict and normal routes differ mainly in hue; their colours have a contrast of only 1.89:1.
- On a phone the legend is closed at first, and with it the note that the moving lights are not real ships. The text below the map does say that routes are modelled.
- Without JavaScript the key for the lamps still shows, although the lamps do not.

**Next steps**

1. Run `export.py` and compare the result with the current page.
2. Test on a real phone, in Safari and Firefox, and with a screen reader.
3. Place the map card below the map on phones.
4. Store route directions in `map.json`, so the lights do not depend on order.
5. Hide the lamp key when there is no JavaScript.
