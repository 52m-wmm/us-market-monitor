-- A finished daily publication is unique by market date. Data and this receipt
-- must commit in one batch. Failures/blocked runs never count as success.
CREATE TABLE update_runs (
  market_date TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK(status IN ('blocked','running','failed','succeeded')),
  attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 3),
  lease_until TEXT,
  next_retry_at TEXT,
  succeeded_at TEXT,
  error_code TEXT,
  CHECK((status = 'succeeded') = (succeeded_at IS NOT NULL))
) STRICT;
