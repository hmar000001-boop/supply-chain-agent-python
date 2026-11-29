CREATE TABLE b6_resource_budget (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    execution_id text NOT NULL,
    deadline timestamptz NOT NULL,
    budget_payload jsonb NOT NULL CHECK (jsonb_typeof(budget_payload) = 'object'),
    consumed_payload jsonb NOT NULL CHECK (jsonb_typeof(consumed_payload) = 'object'),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (scope_id, execution_id),
    CHECK (updated_at >= created_at)
);

CREATE TABLE b6_resource_budget_reservation (
    scope_id text NOT NULL,
    execution_id text NOT NULL,
    reservation_id text NOT NULL,
    status text NOT NULL CHECK (status IN ('ACTIVE','COMMITTED','RELEASED')),
    owner_id text,
    lease_expires_at timestamptz,
    fencing_token bigint NOT NULL CHECK (fencing_token >= 0),
    operation_started_at timestamptz,
    reserved_payload jsonb NOT NULL CHECK (jsonb_typeof(reserved_payload) = 'object'),
    actual_payload jsonb,
    recovery text NOT NULL CHECK (recovery IN ('NONE','EXPIRED_BEFORE_START','EXPIRED_AFTER_START_CONSERVATIVELY_CHARGED','EXPLICITLY_RELEASED')),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (scope_id, execution_id, reservation_id),
    FOREIGN KEY (scope_id, execution_id) REFERENCES b6_resource_budget(scope_id, execution_id),
    CHECK ((owner_id IS NULL) = (lease_expires_at IS NULL)),
    CHECK (owner_id IS NULL OR length(btrim(owner_id)) > 0),
    CHECK (owner_id IS NULL OR fencing_token >= 1),
    CHECK (operation_started_at IS NULL OR owner_id IS NOT NULL),
    CHECK ((status = 'COMMITTED') = (actual_payload IS NOT NULL)),
    CHECK (
        (status = 'ACTIVE' AND recovery = 'NONE') OR
        (status = 'COMMITTED' AND recovery IN ('NONE','EXPIRED_AFTER_START_CONSERVATIVELY_CHARGED')) OR
        (status = 'RELEASED' AND recovery IN ('EXPIRED_BEFORE_START','EXPLICITLY_RELEASED'))
    ),
    CHECK (recovery <> 'EXPIRED_AFTER_START_CONSERVATIVELY_CHARGED' OR
           (status = 'COMMITTED' AND operation_started_at IS NOT NULL)),
    CHECK (recovery <> 'EXPIRED_BEFORE_START' OR
           (status = 'RELEASED' AND operation_started_at IS NULL AND owner_id IS NOT NULL)),
    CHECK (recovery <> 'EXPLICITLY_RELEASED' OR
           (status = 'RELEASED' AND operation_started_at IS NULL)),
    CHECK (updated_at >= created_at)
);
CREATE INDEX b6_resource_budget_expired_lease_idx ON b6_resource_budget_reservation(scope_id, execution_id, lease_expires_at) WHERE status = 'ACTIVE';

CREATE TABLE external_observation (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    observation_id text NOT NULL,
    execution_id text NOT NULL,
    payload_fingerprint char(64) NOT NULL CHECK (payload_fingerprint ~ '^[0-9a-f]{64}$'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    observed_at timestamptz NOT NULL,
    PRIMARY KEY (scope_id, observation_id)
);
CREATE INDEX external_observation_execution_idx ON external_observation(scope_id, execution_id, observed_at DESC);

CREATE TABLE runtime_execution_artifact (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    artifact_id text NOT NULL,
    execution_id text NOT NULL,
    artifact_kind text NOT NULL,
    payload_fingerprint char(64) NOT NULL CHECK (payload_fingerprint ~ '^[0-9a-f]{64}$'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL,
    PRIMARY KEY (scope_id, artifact_id)
);
CREATE INDEX runtime_execution_artifact_execution_idx ON runtime_execution_artifact(scope_id, execution_id, artifact_kind, created_at DESC);
