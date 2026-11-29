CREATE TABLE coala_working_memory (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    memory_id text NOT NULL,
    version bigint NOT NULL CHECK (version >= 0),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (scope_id, memory_id),
    CHECK (updated_at >= created_at),
    CHECK (expires_at > created_at)
);
CREATE INDEX coala_working_memory_expiry_idx ON coala_working_memory(scope_id, expires_at);

CREATE TABLE coala_episode (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    episode_id text NOT NULL,
    version bigint NOT NULL CHECK (version >= 0),
    status text NOT NULL CHECK (status IN ('RECORDED','VERIFIED','REJECTED','SUPERSEDED')),
    completed_at timestamptz NOT NULL,
    recorded_at timestamptz NOT NULL,
    verified_at timestamptz,
    superseded_at timestamptz,
    retention_until timestamptz,
    idempotency_key text,
    payload_fingerprint char(64) NOT NULL CHECK (payload_fingerprint ~ '^[0-9a-f]{64}$'),
    entity_keys text[] NOT NULL DEFAULT ARRAY[]::text[],
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (scope_id, episode_id),
    CHECK (recorded_at >= completed_at),
    CHECK ((status = 'RECORDED') = (retention_until IS NOT NULL)),
    CHECK ((status IN ('VERIFIED','SUPERSEDED')) = (verified_at IS NOT NULL)),
    CHECK ((status = 'SUPERSEDED') = (superseded_at IS NOT NULL))
);
CREATE UNIQUE INDEX coala_episode_idempotency_idx ON coala_episode(scope_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX coala_episode_verified_idx ON coala_episode(scope_id, status, verified_at DESC, completed_at DESC);
CREATE INDEX coala_episode_entity_idx ON coala_episode USING gin(entity_keys);
CREATE INDEX coala_episode_retention_idx ON coala_episode(scope_id, retention_until) WHERE status = 'RECORDED';

CREATE TABLE coala_semantic_fact (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    fact_id text NOT NULL,
    revision bigint NOT NULL CHECK (revision >= 0),
    status text NOT NULL CHECK (status IN ('PROPOSED','ACTIVE','REJECTED','SUPERSEDED')),
    entity_type text NOT NULL,
    entity_id text NOT NULL,
    predicate text NOT NULL,
    valid_from timestamptz NOT NULL,
    valid_to timestamptz,
    recorded_at timestamptz NOT NULL,
    activated_at timestamptz,
    superseded_at timestamptz,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (scope_id, fact_id),
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    CHECK ((status IN ('ACTIVE','SUPERSEDED')) = (activated_at IS NOT NULL)),
    CHECK ((status = 'SUPERSEDED') = (superseded_at IS NOT NULL))
);
CREATE INDEX coala_semantic_lookup_idx ON coala_semantic_fact(scope_id, entity_type, entity_id, predicate, valid_from);

CREATE TABLE coala_procedural_version (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    procedure_id text NOT NULL,
    procedure_key text NOT NULL,
    version_number integer NOT NULL CHECK (version_number >= 1),
    lifecycle_revision bigint NOT NULL CHECK (lifecycle_revision >= 0),
    status text NOT NULL CHECK (status IN ('DRAFT','VALIDATED','ACTIVE','RETIRED','REJECTED')),
    activated_at timestamptz,
    retired_at timestamptz,
    artifact_sha256 char(64) NOT NULL CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (scope_id, procedure_id),
    UNIQUE (scope_id, procedure_key, version_number),
    CHECK ((status IN ('ACTIVE','RETIRED')) = (activated_at IS NOT NULL)),
    CHECK ((status = 'RETIRED') = (retired_at IS NOT NULL))
);
CREATE UNIQUE INDEX coala_procedural_one_active_idx ON coala_procedural_version(scope_id, procedure_key) WHERE status = 'ACTIVE';
CREATE INDEX coala_procedural_history_idx ON coala_procedural_version(scope_id, procedure_key, version_number);
