-- Minimal Phase 0 schema bootstrap for DriftDoctor incident store.
-- Expanded in Phase 4 (heal rules, rollback metadata, memory priors, full audit log).

CREATE TABLE IF NOT EXISTS incidents (
    incident_id TEXT PRIMARY KEY,
    column_name TEXT NOT NULL,
    producer_id TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    family TEXT,
    parameter JSONB,
    confidence DOUBLE PRECISION,
    verdict TEXT,
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS heal_rules (
    rule_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL DEFAULT 1,
    column_name TEXT NOT NULL,
    producer_id TEXT,
    family TEXT NOT NULL,
    parameter JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS audit_log (
    event_id BIGSERIAL PRIMARY KEY,
    incident_id TEXT REFERENCES incidents(incident_id),
    rule_id TEXT REFERENCES heal_rules(rule_id),
    action TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT 'system',
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
