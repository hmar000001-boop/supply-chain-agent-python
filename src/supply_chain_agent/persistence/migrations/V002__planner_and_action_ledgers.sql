CREATE TABLE planner_session (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    session_id text NOT NULL,
    planner_id text NOT NULL,
    request_fingerprint char(64) NOT NULL CHECK (request_fingerprint ~ '^[0-9a-f]{64}$'),
    algorithm_fingerprint char(64) NOT NULL CHECK (algorithm_fingerprint ~ '^[0-9a-f]{64}$'),
    revision bigint NOT NULL CHECK (revision >= 0),
    status text NOT NULL CHECK (status IN ('ACTIVE','PAUSED','COMPLETED','FAILED','CANCELLED')),
    counters jsonb NOT NULL CHECK (jsonb_typeof(counters) = 'object'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (scope_id, session_id),
    CHECK (updated_at >= created_at)
);
CREATE INDEX planner_session_status_idx ON planner_session(scope_id, status, updated_at DESC);

CREATE TABLE action_operation_ledger (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    principal_id text NOT NULL,
    action_id text NOT NULL,
    idempotency_key text NOT NULL,
    operation_id text NOT NULL UNIQUE,
    request_fingerprint char(64) NOT NULL CHECK (request_fingerprint ~ '^[0-9a-f]{64}$'),
    state text NOT NULL CHECK (state IN ('IN_PROGRESS','COMPLETED','FAILED','UNKNOWN_OUTCOME')),
    started_at timestamptz NOT NULL,
    completed_at timestamptz,
    receipt_payload jsonb,
    failure_payload jsonb,
    revision bigint NOT NULL DEFAULT 0 CHECK (revision >= 0),
    PRIMARY KEY (scope_id, principal_id, action_id, idempotency_key),
    CHECK ((state = 'COMPLETED') = (receipt_payload IS NOT NULL)),
    CHECK ((state IN ('FAILED','UNKNOWN_OUTCOME')) = (failure_payload IS NOT NULL)),
    CHECK (state <> 'UNKNOWN_OUTCOME' OR
           COALESCE((failure_payload #>> '{fields,retryable}')::boolean, false) = false),
    CHECK (completed_at IS NULL OR completed_at >= started_at)
);
CREATE INDEX action_operation_state_idx ON action_operation_ledger(scope_id, state, started_at);

CREATE TABLE runtime_approval (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    approval_id text NOT NULL,
    execution_id text NOT NULL,
    candidate_set_id text NOT NULL,
    candidate_id text NOT NULL,
    intention_id text NOT NULL,
    intention_version bigint NOT NULL CHECK (intention_version >= 0),
    status text NOT NULL CHECK (status IN ('PENDING','APPROVED','DENIED','EXPIRED','REVOKED')),
    revision bigint NOT NULL DEFAULT 0 CHECK (revision >= 0),
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL,
    decided_at timestamptz,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (scope_id, approval_id),
    CHECK (expires_at > created_at),
    CHECK ((status = 'PENDING') = (decided_at IS NULL))
);
CREATE INDEX runtime_approval_binding_idx ON runtime_approval(scope_id, execution_id, candidate_set_id, candidate_id, intention_id, intention_version);
