# Tide Table: a stock research pipeline

Collects ship traffic, page views, online sales, company filings, share prices, and the prices and trade flows of key
commodities into Postgres, tests whether the first three move before share prices do, calculates a likely price range for
each stock and industry, and shows what it finds in a dashboard for your own analysis.

It is a project for research and learning, not investment advice. Nothing in it says buy or sell.

![The price matrix: stocks grouped by industry, each with a likely price range 5, 20 and 60 trading days ahead](docs/images/price-matrix.jpg)

**What it found.** No forecast of a price's direction beat "no change" clearly enough to be trusted: 0 of 51 cells in the
backtest before 2026. The 80% ranges held up on average. In 2026, a year kept aside and scored once after the method was
fixed, they contained 80%, 81% and 86% of outcomes at 5, 20 and 60 trading days. The 60-day figure rests on only four
separate periods per stock, and one stock stayed inside its range just 43% of the time.

- [Demo](https://arinb44.github.io/tide-table/): the ranges, their record and the supply chain map as a static page, a snapshot whose date it shows. Made by [demo/export.py](demo/export.py), without prices or exact tonnages
- [Findings reports](docs/reports/): what the tests found, and what they could not have found
- [System design course](docs/course/README.md): twelve lessons that build this system step by step, for beginners

```mermaid
flowchart LR
    subgraph Sources
        P[IMF PortWatch<br>straits and ports]
        W[Wikipedia]
        C[US Census]
        S[SEC EDGAR]
        Y[Yahoo Finance]
        M[IMF and World Bank<br>commodity prices]
        T[UN Comtrade<br>who buys from whom]
        G[GDELT<br>news reports of strikes]
        K[Keepa, optional]
    end
    Q[(jobs<br>one per port, ticker, article)] --> N[workers]
    Sources --> N
    N --> D[(observations<br>every value with two dates)]
    D --> A[analysis<br>lead-lag tests]
    D --> F[price matrix<br>ranges and backtest]
    F --> B[dashboard]
    A --> B
    A --> R[Markdown report]
```

Everything runs on your computer. The program is plain Python and SQL and uses no AI models.

## What you need

- [Docker](https://docs.docker.com/get-started/get-docker/) with Compose, for Postgres
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python 3.12 or newer and the packages
- About 1 GB of free disk space and an internet connection. No account or key is needed

The commands are for macOS, Linux, or WSL on Windows.

## From clone to dashboard

```bash
git clone <address of this repository> stock-pipeline
cd stock-pipeline
cp .env.example .env
docker compose up -d --wait
uv sync
uv run pipeline migrate
```

This starts Postgres on port 55432, reachable only from your computer, and creates the tables. If that port is taken,
change `PGPORT` in `.env` first. The password in `.env.example` is for local use only.

Now load the data. This is the slow step:

```bash
uv run pipeline ingest --all
uv run pipeline disruptions
uv run pipeline conflicts
```

Then open the dashboard. It prints its address, normally http://localhost:8501, and only this computer can open it.

```bash
uv run streamlit run src/pipeline/dashboard/app.py
```

The first page, "Price matrix", shows for every followed stock and industry a likely price range 5, 20 and 60 trading days
ahead. About 8 of 10 outcomes should fall inside. The stronger the blue of a cell, the wider its range. Click a cell to see
the price of the last year and how such ranges did in a backtest, which only uses what was known on each past day. A calculated
price is shown only where the model beat "no change" in that backtest. Elsewhere the centre of the range is the last price.
Results from 1 January 2026 on are shown apart, because those days had no part in choosing the method. It is explained
in [src/pipeline/analysis/forecast.py](src/pipeline/analysis/forecast.py).

![The supply chain map: cargo at the followed ports and straits, and the likely sea routes of one commodity](docs/images/supply-chain-map.jpg)

The page "Supply chain map" shows the cargo at every followed port and strait, the likely sea routes of one commodity at a
time, its price, and the conflicts beside them. The cargo is by type of ship, because no free source was found that says which
commodity passes each port worldwide. The routes are modelled from yearly trade over the sea lanes in
[config/lanes.toml](config/lanes.toml). They are the normal shortest way, not voyages that anyone observed.

### How long the first load takes

About 45 minutes, mostly waiting on purpose. The sources are free, and these are their limits:

| Source | Parts | Pace | Roughly |
|---|---|---|---|
| `portwatch_ports` | 45 ports | one request every 15 seconds, one at a time | 12 minutes |
| `wikipedia` | 19 articles | one request every 7 seconds, one at a time | 2 minutes |
| `portwatch` | 28 straits and canals | one request every 10 seconds, one at a time | 5 minutes |
| `comtrade` | 11 commodities, 7 years | one request every 5 seconds, one at a time | 15 minutes |
| `yahoo_futures`, `imf_prices`, `world_bank_prices` | 14 price series | one request a second or less | 1 minute |
| `yahoo`, `sec_edgar`, `census` | 28 in all | one or two requests a second | under a minute |
| `conflicts`, a command of its own | one file per day since 1 January 2026, 2 GB in all | one a second | 10 minutes |

- The IMF's server counts work, 6,000 units a minute, and a port's whole history costs about 1,300. Hence the 15
  seconds. The IMF also asks for permission before automated bulk downloads, so the list of ports is kept short.
  Please leave both as they are.
- The quota may be used up by others too. The server then asks to wait a minute, and the load waits: a refresh of all ship data took 29 minutes on a busy morning. If that goes on for
  15 minutes, the remaining ship jobs fail with "stayed over its quota". Nothing stored is lost: run `ingest` again later.
- The IMF's service is down on Tuesdays from 6 to 9 in the morning, New York time.
- Extra workers can shorten the load to about 15 minutes, the time UN Comtrade needs, if the IMF's quota allows. While `ingest` is running, start one or
  two in other terminals with `uv run pipeline worker`, and stop them with Ctrl-C. They never exceed a source's limit.
- `--start 2024-01-01` loads less history. It saves little time, because the pauses stay. The tests need the years
  since 2019, and the next `ingest` without `--start` will load them.
- You can stop with Ctrl-C and run the same command again. Nothing is stored twice. Parts that finished only ask for
  recent days.

If something fails, `uv run pipeline status` shows the reason. The other parts are not affected, and the next `ingest`
tries again.

## Daily use

```bash
uv run pipeline ingest --all
uv run pipeline conflicts
uv run pipeline status
uv run pipeline report
```

- `ingest` asks each source again for the last 400 days before its latest full load, to catch corrections. It takes
  about as long as the first time because of the pauses, but moves far less data. PortWatch publishes once a week, on
  Tuesdays, so on other days you can name single sources: `uv run pipeline ingest yahoo`.
- `conflicts` fetches the days of news reports that are missing, usually one.
- `status` shows what is stored, how new it is, and the last errors.
- `report` writes the findings to `docs/reports/`, named after the day. `--output some/file.md` writes elsewhere.

Trade between countries is yearly, and some countries report or correct a year more than 400 days after its end. To pick
those up, run `uv run pipeline ingest comtrade --start 2024-01-01` once a year, with the first year to ask for again.

`docker compose stop` stops Postgres and keeps the data. `docker compose up -d --wait` starts it again.

The IMF announced that PortWatch updates pause from early 2027 while it changes its data provider. Jobs for
`portwatch` and `portwatch_ports` will then fail with "no rows from ...". Everything already stored stays usable.

### Build the demo page every week

`demo/refresh.sh` fetches new data and builds the demo page in `output/site`. It publishes nothing unless you add `--publish`. A source that is down
only gives a warning, and if the page cannot be built, the last good one stays. To run it every Wednesday at 10:00, after
PortWatch's update on Tuesday, add this line with `crontab -e`, with your own path:

```
0 10 * * 3 /path/to/stock-pipeline/demo/refresh.sh >> /path/to/stock-pipeline/output/refresh.log 2>&1
```

Postgres must be running and the computer awake. On a Mac, keep the project outside Documents, Desktop and Downloads:
macOS blocks scheduled jobs from reading those folders. To look at the page, run
`python3 -m http.server --directory output/site 8600 --bind 127.0.0.1` and open http://localhost:8600.

[demo/SETUP.md](demo/SETUP.md) explains how to host it on a computer that is always on, with Docker or with GitHub Pages.

## Add your own

### A ticker

Add a block to [config/tickers.toml](config/tickers.toml). The comment at the top explains each line. The CIK is the
company's number at the SEC, which you can find with the
[SEC's company search](https://www.sec.gov/edgar/searchedgar/companysearch).

```toml
[[company]]
ticker = "NKE"
cik = "0000320187"
industry = "Consumer brands"
exposure = ["consumer", "shipping"]
wikipedia_articles = ["Nike, Inc."]
reason = "Why ship traffic or consumer demand could move before this share."
```

`industry` is the group it belongs to in the price matrix. Use one that is in the file, or write a new one. Then run
`uv run pipeline ingest --all`. A new ticker gets its whole history, the others only recent days. The price matrix needs
about 560 trading days of prices before it shows a range.

To test the ticker against ship traffic as well, add a `[[link]]` to [config/exposure.toml](config/exposure.toml) with a
document that names the ports or routes the company uses. Without one, the tests and the price matrix leave ships out for it.

### A commodity

Add a `[[commodity]]` block to [config/commodities.toml](config/commodities.toml), the only place that knows its customs
codes, the countries whose imports are asked for, and its price series with their units. Check each unit against a second
source: the label can be wrong. Then run `uv run pipeline ingest --all`. The map draws its routes by itself. If it leaves
a country from another port than most goods do, add that under `exports_of` in [config/lanes.toml](config/lanes.toml).

### A port

1. Add a `[[port]]` block to [config/ports.toml](config/ports.toml) with PortWatch's id and its exact name for the
   port. If the name is wrong, the job's error shows the right one.
2. Add its latitude and longitude under `[coordinates]` in the same file, for the map.
3. Change the number 45 in `test_the_number_of_ports_is_limited` in
   [tests/foundation/test_config.py](tests/foundation/test_config.py).
4. Run `uv run pipeline ingest portwatch_ports`.

The most is 45 ports, out of respect for the IMF's terms, and the list is full: replace one, or ask the IMF first.

### A connector

Create `src/pipeline/connectors/<source>.py` with a function `fetch(start, end)` that yields observations. The file's
name becomes the source's name, and nothing needs to be registered. The guide with two complete examples is at the top
of [src/pipeline/connectors/\_\_init\_\_.py](src/pipeline/connectors/__init__.py). The hard part is always
`available_date`, the first day the public could know a value. [Lesson 3](docs/course/03-two-dates.md) shows what goes
wrong with it.

Two tests list the sources on purpose and will ask you to add yours: `test_every_source_is_credited` in
[tests/report/test_report.py](tests/report/test_report.py), which wants a line in `CREDIT` of
[src/pipeline/report.py](src/pipeline/report.py), and one in
[tests/connectors/test_sources.py](tests/connectors/test_sources.py).

### A Keepa key

Keepa sells the history of Amazon sales ranks. The connector is off until you add a key.

1. Put `KEEPA_API_KEY=...` in `.env`. Git ignores that file, so the key stays on your computer.
2. List products in [config/amazon_products.toml](config/amazon_products.toml).
3. Run `uv run pipeline ingest keepa`, and compare a few numbers with Keepa's website.

This connector was written from Keepa's published client and tested on a made-up answer. It has never been run against
the real service. The dashboard and the tests do not use its data yet.

## Tests

```bash
uv run pytest
```

The tests need the running Postgres. They use databases of their own (the name in `.env` plus `_test`, and others that
begin with that name) and never touch your data or the network. They also run the course's exercises and check that
the files and names mentioned in this README and in the course exist.

The saved answers in [tests/connectors/fixtures](tests/connectors/fixtures) marked SYNTHETIC have the real format but
made-up numbers, because Yahoo, UN Comtrade and the IMF restrict passing their data on.

## Sources and credits

| Data | Source |
|---|---|
| Ships and cargo at straits, canals and ports | Sources: Kpler; UN Global Platform; IMF PortWatch (portwatch.imf.org) |
| Storms, floods and other disruptions | Global Disaster Alert and Coordination System (GDACS); IMF PortWatch (portwatch.imf.org) |
| News reports of military force | The GDELT Project (gdeltproject.org). News reports, not confirmed events |
| Outline of the land on the map | Natural Earth, public domain |
| Page views | Wikimedia page views |
| Online retail sales | US Census Bureau |
| Company filings | SEC EDGAR |
| Share prices | Yahoo Finance, through an unofficial endpoint that can stop without notice |
| Futures prices of oil, diesel, US gas and copper | Yahoo Finance, the same endpoint |
| Monthly prices of LNG, DAP, copper, cobalt, rare earths and lithium | IMF Primary Commodity Prices |
| Monthly prices of urea and potash | World Bank Commodity Price Data (The Pink Sheet), CC BY 4.0 |
| Commodity trade between countries, per year | UN Comtrade Database (comtradeplus.un.org), free preview |
| Amazon sales ranks, optional | Keepa |

Show these credits wherever you show the data, and read each source's terms before you use the data for more than your
own research. Why no customs data is included: [docs/research/customs_data.md](docs/research/customs_data.md).

## Limits

- The histories are short. Strict tests of ship traffic begin on 15 November 2023, when PortWatch opened, or at the
  end of 2024 for container ships. Only a strong pattern could show.
- Past values are today's corrected versions. A correction made before your first load is invisible.
- The companies and their links to ports were chosen in 2026, so there is hindsight in the choice.
- The price matrix has only about 18 separate 60-day returns per stock to be judged by. It can only notice strong patterns.
- Ship counts depend on radio signals. Lost or faked signals look like missing ships.
- Sea routes are modelled between one or a few main ports per country. The model does not know pipelines that avoid a
  strait, such as those to Yanbu and Fujairah, nor the detours that ships take around a war.
- A link between a company and a port says that the place matters to it, not how much.

Not investment advice. A pattern in past data, even a real one, does not have to continue.

## License

The code is under the [MIT license](LICENSE). It does not cover the data: each source above has its own terms.
