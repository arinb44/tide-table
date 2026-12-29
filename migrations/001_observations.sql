-- Every source writes to one narrow table, so a new source needs no schema change.

-- One row per thing we track over time, for example (yahoo, close_usd, AMZN).
-- Observations carry its 4-byte id instead of repeating three strings a million times.
CREATE TABLE series (
    id     integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL,
    metric text NOT NULL,
    entity text NOT NULL,
    UNIQUE (source, metric, entity)
);

-- One row per published version of a value. A revision is a new row with a later
-- available_date, never an overwrite of what was known earlier.
CREATE TABLE observations (
    series_id      integer NOT NULL REFERENCES series,
    observed_date  date NOT NULL,   -- the date the value describes
    available_date date NOT NULL,   -- the date the public could first know it
    value          double precision NOT NULL,
    ingested_at    timestamptz NOT NULL DEFAULT now(),
    -- Also the read index: one series over a date range is one contiguous index scan.
    PRIMARY KEY (series_id, observed_date, available_date),
    CHECK (available_date >= observed_date),
    CHECK (value > '-Infinity' AND value < 'Infinity')   -- rejects NaN too, which sorts above Infinity
);

-- Readable form for browsing: every version, with names instead of ids.
CREATE VIEW observation_versions AS
SELECT s.source, s.metric, s.entity, o.observed_date, o.available_date, o.value, o.ingested_at
FROM observations o
JOIN series s ON s.id = o.series_id;

-- What was known at the end of day p_as_of: the newest version of each value by then.
-- Without p_as_of it returns the newest version of everything, which is fine for
-- charts but is look-ahead in a backtest.
CREATE FUNCTION observations_as_of(p_source text, p_metric text, p_as_of date DEFAULT 'infinity')
RETURNS TABLE (entity text, observed_date date, available_date date, value double precision)
LANGUAGE sql STABLE AS $$
    SELECT DISTINCT ON (s.entity, o.observed_date)
           s.entity, o.observed_date, o.available_date, o.value
    FROM series s
    JOIN observations o ON o.series_id = s.id
    WHERE s.source = p_source AND s.metric = p_metric AND o.available_date <= p_as_of
    ORDER BY s.entity, o.observed_date, o.available_date DESC
$$;
