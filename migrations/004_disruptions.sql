-- Named events that disturbed ports or chokepoints, from IMF PortWatch: storms, floods,
-- earthquakes, the Red Sea attacks. An event has a name and a list of places, so it does not
-- fit `observations`. Filled by: pipeline disruptions
--
-- Context for a chart, not a signal for a backtest: this holds the IMF's latest version only,
-- and it does not say what was known when. See the module for why.
CREATE TABLE disruptions (
    event_id   bigint PRIMARY KEY,           -- the IMF's
    kind       text NOT NULL,                -- 'tropical cyclone', 'flood', ... or 'other'
    name       text NOT NULL,
    alert      text NOT NULL,                -- GDACS alert level, nearly always RED
    start_date date NOT NULL,
    end_date   date,                         -- null: still going on, as far as the IMF says
    places     text[] NOT NULL,              -- as series.entity: port ids and chokepoint names
    edited_on  date NOT NULL,                -- the IMF's edit date; later edits do not always change it
    first_seen timestamptz NOT NULL DEFAULT now(),   -- when we first stored it; surely public by then
    CHECK (end_date >= start_date)
);
