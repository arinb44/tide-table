# Design spec: Tide Table demo

How the public demo page in `demo/` looks and behaves, and what is still open. Values were read from the code and measured in Chrome 159 on 30 December 2026.

## 1. Overview

Tide Table follows goods at sea and calculates likely price ranges for stocks. The demo is one static page with a snapshot of the results.

| | |
|---|---|
| Readers | Portfolio visitors; curious people without a finance background |
| First job | Show in about a minute what was built and how honestly it was tested |
| Second job | Let a reader explore price ranges and sea routes without finance terms |
| Content | 13 stocks and 4 industries at 3 time spans (51 cells), 11 commodities, 5 named conflicts |
| Technique | Plain HTML, CSS and JavaScript; no framework, no build step, no other hosts |

## 2. Design rationale

- **The map comes first.** The opening text gives the main finding, above the map on a wide screen and below it on a narrow one.
- **The finding is large.** "The model never beat 'no change' clearly enough to be trusted" has its own section with 51 lamps. A lamp lights only where the model clearly did better. None is lit.
- **Light means information.** In this "night harbour", water and shore are dark, and lamp colours mark routes, ranges, links and choices.
- **Width means uncertainty.** A range is drawn as a beam that widens with time.
- **No red and green for up and down.** The page gives a range, not a direction. The alarm colours mark only named conflicts and news of force.
- **Motion explains.** Moving lights show which way goods go.

## 3. Visual foundations

### Colour

There is one dark mode. All tokens are in `demo/tokens.css`. Contrast ratios follow the WCAG formula: text needs 4.5:1, or 3:1 when large; control edges and chart marks need 3:1.

The water behind the map is a gradient; its lightest measured colour is `--sea-moon`.

| Token | Hex | Use | Contrast and background |
|---|---|---|---|
| `--sea` | `#07161d` | Page, controls | Background |
| `--sea-deep` | `#040e13` | Lamps, test, footer | Background |
| `--sea-lit` | `#0f2934` | Map cards, hover, gradient | Background |
| `--sea-moon` | `#17404f` | Lightest water on the map | Background |
| `--land` | `#050f14` | Land | 1.74 on `--sea-moon`; decorative |
| `--coast` | `#4d7280` | Shine on an unlit lamp | Decorative |
| `--line` | `#2a4450` | Quiet rules | 1.79 on `--sea`; decorative |
| `--edge` | `#6d8a95` | Edges of controls and lamps, coastline | 5.01 on `--sea`; 5.31 on `--sea-deep`; 3.04 on `--sea-moon` |
| `--moon` | `#edf1ec` | Main text | 16.11 on `--sea`; 17.07 on `--sea-deep`; 13.26 on `--sea-lit` |
| `--haze` | `#a9bdc2` | Second text | 9.41 on `--sea`; 9.97 on `--sea-deep` |
| `--sodium` | `#ffb65c` | Links, focus, routes, the choice | 10.60 on `--sea`; 6.43 on `--sea-moon` |
| `--lamp` | `#ffe8c0` | Ranges, dots, moving lights | 15.38 on `--sea`; 16.29 on `--sea-deep` |
| `--lamp-off` | `#16272e` | Glass of an unlit lamp | 1.27 on `--sea-deep`; the `--edge` rim carries the shape |
| `--on-light` | `#14100a` | Text on lit surfaces | 10.92 on `--sodium`; 15.84 on `--lamp` |
| `--ship-container` | `#86c9ef` | Container ships | 6.17 on `--sea-moon` |
| `--ship-tanker` | `#dea0dc` | Tankers | 5.40 on `--sea-moon` |
| `--ship-bulk` | `#74d0b2` | Dry bulk ships | 6.06 on `--sea-moon` |
| `--ship-other` | `#b4bec0` | Other ships | 5.88 on `--sea-moon` |
| `--alarm` | `#ff4770` | Conflict routes and rings | 5.60 on `--sea`; 3.39 on `--sea-moon` |
| `--alarm-text` | `#ff93a8` | Conflict names and news signs | 9.21 on `--land`; 5.31 on `--sea-moon` |

`--beam-near`, `--beam-mid`, `--beam-far`, `--glow` and `--shadow` are for light and shade only.

### Typography

The typeface is Overpass, one variable font file (weights 300 to 800) under the SIL Open Font License.

| Token | Size | Use |
|---|---|---|
| `--title-l` | 34 to 72 px | Page title, finding |
| `--title-m` | 30 to 48 px | Section titles |
| `--text-xl` | 24 px | Site name, commodity, chosen name |
| `--text-l` | 18 to 22 px | Small headings |
| `--text-m` | 17 px | Body |
| `--text-s` | 15 px | Notes, tables, map cards |
| `--text-xs` | 13 px | Company names |

Body line height is 1.55, title line height 1.06. Weights are 400 for text, 600 for emphasis, 700 for titles, map letters and key numbers, and 800 for the news signs. Map labels are 11 px and the letters inside ports are 9 px.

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

On wide screens most sections have two columns: ranges 1.25 to 1, lamps 1.5 to 1, test 1 to 1.7.

In the wide opening, title and introduction (up to 688 px wide) are on the left; the menu, the pause button and the snapshot line are on the right. The map fills the section; its height is the larger of the screen height minus 72 px and 38.4% of the width plus 336 px. The zoom and reset buttons end 16 px above the bottom of the map or of the first screen, whichever comes first, but never start less than 320 px from the top.

### Map marks

| Mark | Meaning |
|---|---|
| Circle | Port; the size is a class, not an exact figure |
| Diamond | Strait or canal |
| Colour and letter | Main type of ship: C container, T tanker, B dry bulk, G general cargo, V vehicles, ? unknown |
| `--sodium` line | Modelled sea route; at least 0.9 px wide |
| `--alarm` line | Route that passes a named conflict; dashed, at least 2.2 px wide. Where only part of the trade does, the `--sodium` line shows beside it |
| `--alarm` ring | Named conflict at this place |
| ! or !! | News reports of force, raised or high |
| Small moving light | Direction of the largest flow; modelled |

## 4. Page sections

### Harbour (map)

The reader chooses one of 11 commodities; crude oil comes first. Routes appear from west to east, and small lights travel along them. "Pause lights" stops them and becomes "Move lights". The map can be dragged and zoomed. On a wide screen the card opens beside the place and ends inside the window. At 896 px and below it is a full-width panel below the map, and the page scrolls just enough to show it.

| State | Behaviour |
|---|---|
| Hover | A place gets a light rim, a route a wide, faint highlight; both show a card, but only on a wide screen, so that nothing pushes the page down |
| Focus | A place gets a 4 px `--sodium` rim, a route a wide `--lamp` highlight; on a wide screen a place also shows its card |
| Selected | A click, Enter or Space opens the card of a place or route and keeps it open; Esc or the close button closes it |
| Loading | The shore is visible at once; the menu is disabled and says "Loading the routes…" |
| Error | A message asks to reload; the menu is hidden |
| No JavaScript | Shore, title and finding stay; a note links to the README |
| Reduced motion | No moving lights and no pause button; routes appear at once |

### Commodity in words

Beside a text, three lists show shares, with a line under each row. On a phone the lists scroll sideways. The section is hidden on a map error or without JavaScript.

### Finding (51 lamps)

One lamp stands for each cell: 17 names by 3 time spans. The text gives a likely reason: free public data comes out with a delay, so a change is probably already priced in. This is an explanation, not something the backtest shows.

When the board comes into view, each lamp flickers once and goes out, except with reduced motion.

### Ranges and record

The table has 51 buttons. All bars share one scale, and the last price is always at the same place. One choice updates the beam, the sentence, the yearly bars and the record.

| State | Behaviour |
|---|---|
| Start | Amazon, 20 days |
| Hover | Cell background becomes `--sea-lit` |
| Focus | 2 px `--sodium` outline inside the cell |
| Selected | Cell filled with `--sodium`, dark text, `aria-pressed="true"` |
| Phone | One time span at a time; the beam stays at the top; "See its record" jumps down |
| Loading | No indicator; the headings show first |
| Error | Lamps, ranges and test and their menu links give way to one message; headline and map stay |
| No JavaScript | Lamps with their key, ranges, test and the two menu links are hidden |
| Reduced motion | The new range appears at once |

In the yearly bars a dashed line marks the 80% goal. Paler bars have fewer than 200 forecast days. The number of a bar below 25% stands above it; the lowest bar now is 43%, so this was checked with test values.

### Test against the goal

Each dot is one name, placed by how often the outcome fell inside its range. A line marks 80%. The reader switches between "Before 2026" and "Since 2026, kept aside" and the dots move, or change at once with reduced motion. The cell chosen in the table is ringed.

### Conflicts, method, footer

Five conflicts have a date, places and source links. The method has four steps; the footer credits the sources. On hover, links get lighter, with a thicker underline. The conflict list is hidden on a map error or without JavaScript.

## 5. Components and tokens

Parts without a file name are in `demo.js` and `demo.css`.

| Component | Selector or function | Where |
|---|---|---|
| Top bar; controls; opening text | `.bar`; `.helm`; `.lede`, `.stamp` | `index.html`, `demo.css` |
| Map, zoom buttons, card, legend | `.map`, `.buttons`, `.card`, `.key`; `reveal()` scrolls to the card, `routeKeys()` gives routes to the keyboard | `world_map.js`, `world_map.css`, `map_night.css`, `demo.js` |
| Moving lights | `start()`, `lanes()` | `lights.js` |
| Lists with share lines | `.lists`, `list()` | |
| Lamps | `.lamp`, `.board`, `board()` | |
| Range table; beam | `#matrix`, `matrix()`; `#beam`, `beam()` | |
| Button group | `.choice`, `choices()` | |
| Yearly bars; dot strips | `.years`, `chart()`; `.strips`, `strips()` | |

Controls, bars and dots use `--quick` (160 ms) and `--slow` (700 ms). Separate timings: each route fades in over 0.6 s, each lamp flickers for 0.9 s, the beam changes in 0.38 s, and lights move 5 degrees of the map a second.

## 6. Accessibility and responsiveness

The target is WCAG 2.2 level AA. These checks are not a full audit.

| Check | Result |
|---|---|
| Sideways overflow at 375, 768, 1280 and 1920 px | None |
| Console errors, requests to other hosts | None at the four widths |
| Snapshot line on the water behind it | 7.28:1 or more at the four widths |
| Touch targets at 375 and 768 px | Every link, button, menu and summary is at least 44 by 44 px; map ports are smaller |
| Map buttons on wide screens | 36 by 36 px; inside the first screen at five sizes from 897 by 900 to 1920 by 1080 px, including 1280 by 600 px |
| Map card at five sizes from 375 by 667 to 896 by 900 px | Never over the map; after Enter, wholly in view for every place shown at the start. After Enter or Space with crude oil, at 375 by 667 and 768 by 600 px, wholly in view for all 71 places |
| Map card at 1280 by 600, 1280 by 800, 1440 by 900 and 1920 by 1080 px | Inside the window for all 71 places with crude oil |
| Route cards by keyboard at 1280 by 800 and 375 by 667 px | 30 of 30 tried opened in view, closed with Esc and kept the focus |
| Map ports at 375 px | About 13 to 40 px across |
| Focus on a phone | All 17 cells shown stayed clear of the pinned beam |
| Visible focus | 2 px outline on the controls checked with Tab; thicker rim on map places, highlight on routes |
| Reduced motion | No running animation and no moving lights |
| Percentages in the yearly bars | At least 4.5:1, also on the paler bars |

Other support: a "Skip the map" link, labels that describe the charts in words, and live text for changes. On the map, the routes are one Tab stop and the places the next. Arrow keys go from one to the next; on a place, + and − zoom. The first Tab onto routes or places goes to one inside the view, and closing a card returns the focus to its place or route.

| Width | Layout | Map at the start |
|---|---|---|
| Above 896 px | Two columns, legend open | Whole world |
| 641 to 896 px | One column, legend closed, with a line that the lights are not real ships | 250 degrees wide |
| Up to 640 px | Phone: one time span, pinned beam, "Code" as the only menu link, legend as above | 130 degrees wide |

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
| `world_map.js`, `world_map.css` | Map code shared with the dashboard |
| `coast.svg` | Shore shown while the map loads; written by `export.py` |
| `overpass.woff2`, `overpass-OFL.txt` | Font and licence |
| `data.json`, `map.json` | Snapshot of results and map |
| `export.py` | Writes the snapshot, the directions of the lights and the shore, and copies the files |
| `SETUP.md`, `refresh.sh`, `schedule.sh`, `publish.sh` | Hosting guide and scripts |

Before compression, the page and the font licence are about 183 KB without the two data files. `map.json` is about 1.2 MB.

## 8. Decision log

| Decision | Reason |
|---|---|
| Night harbour | Three directions were compared; the project owner chose this one |
| Conflict routes got their own colour, dashes and a 2.2 px minimum | They were hard to tell from normal routes; the dashes do not depend on seeing the hue |
| A second, lighter alarm colour for text | On the lightest water the line colour reaches only 3.39:1, too little for small text |
| Numbers of very low bars stand above them | Dark text would not fit inside |
| Snapshot line moved below the controls, more sea above the coast | It was hard to read over the coast |
| Map buttons also placed by screen height | The reset button was partly below the first screen at 1280 by 800 px |
| Map card below the map at 896 px and narrower | Over the map, it covered 52% to 80% of a phone map at 375 by 812 px |
| A likely reason beside the finding | The project owner asked for it: the data is free and public, not the fastest |
| Card only on request at 896 px and narrower | A passing pointer or focus would push the page down |
| Directions and shore written by `export.py` | The page guessed the first and held a fixed copy of the second |
| Map code of the dashboard left unchanged | One map serves both; `map_night.css` and `demo.js` adapt it here |

## 9. Known issues and next steps

- Safari, Firefox, real phones and screen readers are not tested. This is the next step.
- `export.py` was run once after the redesign, into a separate folder. It wrote every file the page needs; apart from newer results in `data.json`, they equal the files here. The weekly script around it was not run.
- On the lightest water the coastline (3.04:1) and conflict routes (3.39:1) are only just above the 3:1 limit.
- On a phone, ports around China overlap until the reader zooms in.
- In low, wide windows an open card can cover part of the opening text or the menu until it is closed: at 1280 by 600 px, 41 of 71 cards cover the snapshot line; at 1280 by 800 px, 3 do; at 1440 by 900 px, none.
- If the window is made shorter while a card is open, the card does not move until it is opened again.
