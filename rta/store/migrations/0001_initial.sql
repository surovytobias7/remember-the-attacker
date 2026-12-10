-- Event store, version 1. Plain PostgreSQL: 16 locally and in CI, Meko AMP in production.
-- Tables are created in the schema on the search_path (see rta/store/db.py).
--
-- What detectors may read: the day-0 account snapshot and the event stream of a world.
-- Ground truth (labels.jsonl, campaigns.json) is never loaded: no table has a column for it.
-- Times in `events`, `cases`, `decisions` and `pattern_registry` are world (simulated) time.

-- One generated world: a seed of the generator, identified by the digests of its two files.
CREATE TABLE worlds (
    world_id          text PRIMARY KEY CHECK (world_id ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'),
    seed              bigint NOT NULL CHECK (seed >= 0),
    generator_version text NOT NULL,
    start_ts          timestamptz NOT NULL,
    days              integer NOT NULL CHECK (days > 0),
    accounts_sha256   text NOT NULL CHECK (accounts_sha256 ~ '^[0-9a-f]{64}$'),
    events_sha256     text NOT NULL CHECK (events_sha256 ~ '^[0-9a-f]{64}$'),
    loaded_at         timestamptz NOT NULL DEFAULT now()
);

-- Day-0 snapshot: what the bank knows before the event stream starts.
CREATE TABLE accounts (
    world_id              text NOT NULL REFERENCES worlds ON DELETE CASCADE,
    account_id            text NOT NULL,
    home_country          text NOT NULL,
    home_city             text NOT NULL,
    mfa_method            text NOT NULL,
    registered_phone_hash text,
    email_hash            text,
    PRIMARY KEY (world_id, account_id)
);

-- Devices each account had registered on day 0. Devices seen later are read from `events`.
CREATE TABLE devices (
    world_id   text NOT NULL,
    account_id text NOT NULL,
    device_fp  text NOT NULL,
    PRIMARY KEY (world_id, account_id, device_fp),
    FOREIGN KEY (world_id, account_id) REFERENCES accounts ON DELETE CASCADE
);
CREATE INDEX devices_by_fingerprint ON devices (world_id, device_fp);

-- Payees each account had on day 0. Payees added later are `payee_add` events.
CREATE TABLE payees (
    world_id   text NOT NULL,
    account_id text NOT NULL,
    payee_id   text NOT NULL,
    PRIMARY KEY (world_id, account_id, payee_id),
    FOREIGN KEY (world_id, account_id) REFERENCES accounts ON DELETE CASCADE
);
CREATE INDEX payees_by_payee ON payees (world_id, payee_id);

-- The event stream: the common envelope as columns, the channel's fields as `payload`.
CREATE TABLE events (
    world_id    text NOT NULL,
    event_id    text NOT NULL,
    ts          timestamptz NOT NULL,
    channel     text NOT NULL CHECK (channel IN ('login', 'device', 'transaction', 'support')),
    event_type  text NOT NULL,
    account_id  text NOT NULL,
    session_id  text,
    device_fp   text,
    ip          text,
    asn         integer,
    asn_type    text,
    geo_country text,
    geo_city    text,
    ua_family   text,
    os          text,
    payload     jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (world_id, event_id),
    -- Lets a case require that its trigger event belongs to the case's account.
    UNIQUE (world_id, event_id, account_id),
    FOREIGN KEY (world_id, account_id) REFERENCES accounts ON DELETE CASCADE
);
-- Per-account windows (velocity, recent changes) and replay in time order.
CREATE INDEX events_by_account ON events (world_id, account_id, ts);
CREATE INDEX events_by_time ON events (world_id, ts);
-- Exact-entity lookups: which other accounts used this device, address, payee or caller number.
CREATE INDEX events_by_device ON events (world_id, device_fp, ts) WHERE device_fp IS NOT NULL;
CREATE INDEX events_by_ip ON events (world_id, ip, ts) WHERE ip IS NOT NULL;
CREATE INDEX events_by_session ON events (world_id, session_id, ts) WHERE session_id IS NOT NULL;
CREATE INDEX events_by_payee ON events (world_id, (payload ->> 'payee_id'), ts)
    WHERE channel = 'transaction' AND payload ->> 'payee_id' IS NOT NULL;
CREATE INDEX events_by_caller ON events (world_id, (payload ->> 'caller_number_hash'), ts)
    WHERE channel = 'support' AND payload ->> 'caller_number_hash' IS NOT NULL;

-- One detection run: one arm of the evaluation over one world.
CREATE TABLE runs (
    run_id      text PRIMARY KEY CHECK (run_id ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'),
    world_id    text NOT NULL REFERENCES worlds ON DELETE CASCADE,
    arm         text NOT NULL,
    meko_mode   text NOT NULL,
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    config      jsonb NOT NULL DEFAULT '{}'::jsonb,
    -- Lets results carry the run's world, so they can only point at events of that world.
    UNIQUE (run_id, world_id)
);

-- A case groups the suspicious activity of one account that the prefilter escalated. Results
-- carry the run's world_id, so every event they name is an event of the run's own world, and a
-- case's trigger event belongs to the case's account.
CREATE TABLE cases (
    run_id               text NOT NULL,
    world_id             text NOT NULL,
    case_id              text NOT NULL,
    account_id           text NOT NULL,
    trigger_event_id     text NOT NULL,
    opened_at            timestamptz NOT NULL,
    status               text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    closed_at            timestamptz,
    meko_conversation_id text,
    PRIMARY KEY (run_id, case_id),
    UNIQUE (run_id, case_id, world_id),
    FOREIGN KEY (run_id, world_id) REFERENCES runs (run_id, world_id) ON DELETE CASCADE,
    FOREIGN KEY (world_id, trigger_event_id, account_id)
        REFERENCES events (world_id, event_id, account_id) ON DELETE CASCADE,
    CHECK ((status = 'closed') = (closed_at IS NOT NULL))
);
CREATE INDEX cases_by_account ON cases (run_id, account_id, opened_at);
-- Indexes on the referencing side of each foreign key, so deleting a world finds its runs and
-- results without scanning these tables once per deleted event.
CREATE INDEX runs_by_world ON runs (world_id);
CREATE INDEX cases_by_trigger ON cases (world_id, trigger_event_id, account_id);

-- Events gathered into a case; they may belong to other accounts (a shared device, a payee).
CREATE TABLE case_events (
    run_id   text NOT NULL,
    world_id text NOT NULL,
    case_id  text NOT NULL,
    event_id text NOT NULL,
    PRIMARY KEY (run_id, case_id, event_id),
    FOREIGN KEY (run_id, case_id, world_id) REFERENCES cases (run_id, case_id, world_id) ON DELETE CASCADE,
    FOREIGN KEY (world_id, event_id) REFERENCES events ON DELETE CASCADE
);
CREATE INDEX case_events_by_event ON case_events (world_id, event_id);

-- What the decision engine did about one event, and why.
CREATE TABLE decisions (
    run_id         text NOT NULL,
    world_id       text NOT NULL,
    decision_id    text NOT NULL,
    event_id       text NOT NULL,
    case_id        text,
    decided_at     timestamptz NOT NULL,
    action         text NOT NULL CHECK (action IN ('allow', 'step_up', 'hold', 'block')),
    step_up_method text,
    risk_score     double precision CHECK (risk_score >= 0 AND risk_score <= 1),
    rationale      text,
    evidence       jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (run_id, decision_id),
    FOREIGN KEY (run_id, world_id) REFERENCES runs (run_id, world_id) ON DELETE CASCADE,
    FOREIGN KEY (world_id, event_id) REFERENCES events ON DELETE CASCADE,
    FOREIGN KEY (run_id, case_id, world_id) REFERENCES cases (run_id, case_id, world_id) ON DELETE CASCADE,
    CHECK (step_up_method IS NULL OR action = 'step_up')
);
CREATE INDEX decisions_by_event ON decisions (run_id, event_id);
CREATE INDEX decisions_by_world_event ON decisions (world_id, event_id);
CREATE INDEX decisions_by_case ON decisions (run_id, case_id, world_id) WHERE case_id IS NOT NULL;

-- Attack patterns learned during a run: proposed, confirmed by the analyst, or revoked.
-- Revoked patterns stay, so decisions that relied on them can be traced.
CREATE TABLE pattern_registry (
    run_id         text NOT NULL REFERENCES runs ON DELETE CASCADE,
    pattern_id     text NOT NULL,
    status         text NOT NULL CHECK (status IN ('candidate', 'confirmed', 'revoked')),
    summary        text NOT NULL,
    source_case_id text,
    created_at     timestamptz NOT NULL,
    confirmed_at   timestamptz,
    revoked_at     timestamptz,
    revoke_reason  text,
    meko_memory_id text,
    evidence       jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (run_id, pattern_id),
    FOREIGN KEY (run_id, source_case_id) REFERENCES cases ON DELETE CASCADE,
    CHECK (status <> 'confirmed' OR confirmed_at IS NOT NULL),
    CHECK ((status = 'revoked') = (revoked_at IS NOT NULL))
);
-- Deleting a case finds the patterns it proposed without scanning the registry.
CREATE INDEX pattern_registry_by_source_case ON pattern_registry (run_id, source_case_id)
    WHERE source_case_id IS NOT NULL;
