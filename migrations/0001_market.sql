-- Dates are New York market dates; NULL is preserved, never replaced by zero.
CREATE TABLE prices (
  date TEXT PRIMARY KEY CHECK(date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  qqq REAL CHECK(qqq IS NULL OR qqq > 0),
  vix REAL CHECK(vix IS NULL OR vix >= 0)
) STRICT;
CREATE TABLE breadth (
  date TEXT NOT NULL REFERENCES prices(date),
  index_id TEXT NOT NULL CHECK(index_id IN ('sp500','nasdaq100')),
  full_pct REAL CHECK(full_pct BETWEEN 0 AND 100),
  eligible_pct REAL CHECK(eligible_pct BETWEEN 0 AND 100),
  coverage REAL NOT NULL CHECK(coverage BETWEEN 0 AND 100),
  eligible INTEGER NOT NULL CHECK(eligible >= 0 AND eligible <= members),
  members INTEGER NOT NULL CHECK(members > 0),
  lower_pct REAL NOT NULL CHECK(lower_pct BETWEEN 0 AND 100),
  upper_pct REAL NOT NULL CHECK(upper_pct BETWEEN lower_pct AND 100),
  missing_json TEXT NOT NULL CHECK(json_valid(missing_json)),
  PRIMARY KEY(date,index_id),
  CHECK(full_pct IS NULL OR eligible = members)
) STRICT;
CREATE TABLE dataset (
  id INTEGER PRIMARY KEY CHECK(id = 1),
  metadata_json TEXT NOT NULL CHECK(json_valid(metadata_json))
) STRICT;
