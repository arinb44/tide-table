-- News reports of military force, located on the map, from GDELT 1.0. Filled by: pipeline conflicts
--
-- These are REPORTS that a computer read out of news articles, not confirmed events. The place
-- can be wrong, and one strike is reported many times. See connectors/_gdelt.py.
CREATE TABLE conflict_events (
    day          date NOT NULL,              -- the day the reports describe, as GDELT understood it
    code         text NOT NULL,              -- CAMEO event code, such as 195 (aerial weapons)
    lat          double precision NOT NULL,
    lon          double precision NOT NULL,  -- often only the middle of a city
    country      text NOT NULL,              -- FIPS code, not ISO: Cuba is CU, but Oman is MU
    whole_country boolean NOT NULL,          -- the report names no place, so the point is the country's middle
    place        text NOT NULL,              -- GDELT's name for the point, such as Havana, Cuba
    first_public date NOT NULL,              -- when the first file that has it was published
    reports      integer NOT NULL,           -- news articles in that file; later files are not added
    mentions     integer NOT NULL,           -- how often these articles and their copies mention it
    url          text CHECK (url ~ '^https?://'),   -- the article with most mentions
    PRIMARY KEY (day, code, lat, lon, country, whole_country),
    CHECK (first_public > day),
    CHECK (reports > 0)
);
CREATE INDEX ON conflict_events (first_public);

-- The daily files that are fully loaded, so a stopped load goes on where it was, and a day
-- without reports can be told from a day we never read.
CREATE TABLE conflict_days (
    day       date PRIMARY KEY,
    loaded_at timestamptz NOT NULL DEFAULT now()
);
