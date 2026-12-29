-- The work queue. One job is "fetch this source for this date range".
--
--   queued --claim--> running --> succeeded
--     ^                  |
--     +--error or dead---+--> failed   (attempts used up)
CREATE TABLE jobs (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source           text NOT NULL,
    start_date       date NOT NULL,
    end_date         date NOT NULL,
    status           text NOT NULL DEFAULT 'queued'
                     CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    attempts         integer NOT NULL DEFAULT 0,
    max_attempts     integer NOT NULL DEFAULT 4,
    run_at           timestamptz NOT NULL DEFAULT now(),  -- not before; retries move it later
    worker           text,                                -- host:pid of the latest claim
    lease_expires_at timestamptz,                         -- past this, the worker is presumed dead
    last_error       text,                                -- kept after a successful retry
    rows_written     integer,
    created_at       timestamptz NOT NULL DEFAULT now(),
    started_at       timestamptz,
    finished_at      timestamptz,
    CHECK (start_date <= end_date)
);

-- Partial indexes stay small however many finished jobs pile up.
CREATE INDEX jobs_queued ON jobs (run_at, id) WHERE status = 'queued';
CREATE INDEX jobs_running ON jobs (lease_expires_at) WHERE status = 'running';
