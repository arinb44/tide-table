-- A source can split its work: one job per ticker, article, chokepoint and so on.
-- One bad part then fails alone, and several workers can share one source.
ALTER TABLE jobs ADD COLUMN part text;   -- null: the whole source in one job
