CREATE TABLE metric_updates (
  metric TEXT PRIMARY KEY CHECK(metric IN ('qqq','vix','sp500','nasdaq100')),
  market_date TEXT NOT NULL REFERENCES prices(date),
  succeeded_at TEXT NOT NULL
) WITHOUT ROWID, STRICT;
