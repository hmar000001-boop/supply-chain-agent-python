CREATE TABLE b1_memory_feature_state (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    memory_kind text NOT NULL,
    memory_item_id text NOT NULL,
    memory_item_version bigint NOT NULL CHECK (memory_item_version >= 0),
    revision bigint NOT NULL CHECK (revision >= 0),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (scope_id, memory_kind, memory_item_id, memory_item_version)
);

CREATE TABLE b2_recovery_procedure_draft (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    draft_id text NOT NULL,
    version bigint NOT NULL CHECK (version >= 0),
    status text NOT NULL CHECK (status IN ('DRAFT','APPROVED','REJECTED','EXPIRED')),
    expires_at timestamptz NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (scope_id, draft_id),
    CHECK (updated_at >= created_at),
    CHECK (expires_at > created_at)
);
CREATE INDEX b2_recovery_procedure_expiry_idx ON b2_recovery_procedure_draft(scope_id, status, expires_at);

CREATE TABLE b2_recovery_procedure_artifact (
    artifact_sha256 char(64) PRIMARY KEY CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
    artifact_location text NOT NULL UNIQUE,
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    payload bytea NOT NULL CHECK (octet_length(payload) BETWEEN 1 AND 262144),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (artifact_location = 'urn:sha256:' || artifact_sha256)
);

CREATE TABLE b3_workspace_consumer_receipt (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    receipt_id text NOT NULL,
    workspace_id text NOT NULL,
    consumer_id text NOT NULL,
    status text NOT NULL CHECK (status IN ('ACCEPTED','REJECTED','FAILED')),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (scope_id, receipt_id),
    UNIQUE (scope_id, workspace_id, consumer_id)
);
CREATE TABLE b3_downstream_outcome (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    idempotency_key text NOT NULL,
    receipt_id text NOT NULL,
    candidate_id text NOT NULL,
    candidate_fingerprint char(64) NOT NULL CHECK (candidate_fingerprint ~ '^[0-9a-f]{64}$'),
    signal text NOT NULL CHECK (signal IN ('USEFUL','HARMFUL','NEUTRAL')),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (scope_id, idempotency_key),
    FOREIGN KEY (scope_id, receipt_id) REFERENCES b3_workspace_consumer_receipt(scope_id, receipt_id)
);

CREATE TABLE b4_recovery_intention (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    intention_id text NOT NULL,
    version bigint NOT NULL CHECK (version >= 0),
    objective_fingerprint char(64) NOT NULL CHECK (objective_fingerprint ~ '^[0-9a-f]{64}$'),
    status text NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (scope_id, intention_id),
    CHECK (updated_at >= created_at)
);
CREATE TABLE b4_recovery_intention_history (
    scope_id text NOT NULL,
    intention_id text NOT NULL,
    sequence bigint NOT NULL CHECK (sequence >= 1),
    from_version bigint NOT NULL CHECK (from_version >= -1),
    to_version bigint NOT NULL CHECK (to_version = from_version + 1),
    occurred_at timestamptz NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (scope_id, intention_id, sequence),
    UNIQUE (scope_id, intention_id, to_version),
    FOREIGN KEY (scope_id, intention_id) REFERENCES b4_recovery_intention(scope_id, intention_id)
);

CREATE TABLE b6_uncertainty_calibration_profile (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    profile_id text NOT NULL,
    target_id text NOT NULL,
    profile_version bigint NOT NULL CHECK (profile_version > 0),
    status text NOT NULL CHECK (status IN ('TRAINED','VALIDATED','ACTIVE','RETIRED')),
    training_dataset_fingerprint char(64) NOT NULL CHECK (training_dataset_fingerprint ~ '^[0-9a-f]{64}$'),
    validation_dataset_fingerprint char(64),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (scope_id, profile_id),
    UNIQUE (scope_id, target_id, profile_id, profile_version),
    CHECK (validation_dataset_fingerprint IS NULL OR validation_dataset_fingerprint <> training_dataset_fingerprint),
    CHECK (updated_at >= created_at)
);
CREATE UNIQUE INDEX b6_calibration_one_active_idx ON b6_uncertainty_calibration_profile(scope_id, target_id) WHERE status = 'ACTIVE';
