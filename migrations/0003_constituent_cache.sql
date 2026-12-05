-- A date-first primary key supports rolling expiry without an extra index.
CREATE TABLE constituent_closes (
  market_date TEXT NOT NULL,
  symbol TEXT NOT NULL,
  asof TEXT NOT NULL,
  close_usd REAL NOT NULL CHECK(close_usd > 0),
  PRIMARY KEY (market_date, symbol, asof)
) WITHOUT ROWID, STRICT;
