-- Event store, version 2: exact identifiers of confirmed attacks that one detector shares with others
-- (docs/shared-identifiers.md). Only the opt-in rta/detect/shared_identifiers.py writes or reads this table.
--
-- No identifier is stored: `lookup` is a keyed hash of its kind and value, and the key is never in the database.
-- A reader trusts no column by itself: `signature` covers all the others but `world_id`.

CREATE TABLE shared_identifiers (
    -- Where the row is. A reader asks for the rows of its own world.
    world_id     text NOT NULL REFERENCES worlds ON DELETE CASCADE,
    lookup       text NOT NULL CHECK (lookup ~ '^[0-9a-f]{64}$'),
    -- The world it was signed for. It differs from world_id only in a row that somebody copied.
    scope        text NOT NULL,
    -- The analyst's confirmation it comes from, and the detector that signed it.
    confirmed_at timestamptz NOT NULL CHECK (isfinite(confirmed_at) AND confirmed_at >= '1970-01-01 00:00:00+00'),
    agent        text NOT NULL,
    run          text NOT NULL,
    feed_id      text NOT NULL,
    pattern_id   text NOT NULL,
    -- Empty for a row that nobody signed. Such a row can be stored, so that the trace can name it.
    signature    text NOT NULL DEFAULT '',
    -- Every column: only a row that is there already, exactly as it is, stops a write. So no forged or changed
    -- row can take the place of a genuine one. A search uses the first two.
    PRIMARY KEY (world_id, lookup, scope, confirmed_at, agent, run, feed_id, pattern_id, signature)
);
