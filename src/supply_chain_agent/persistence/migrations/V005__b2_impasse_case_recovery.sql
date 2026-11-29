CREATE TABLE b2_impasse_case (
    scope_id text NOT NULL CHECK (length(btrim(scope_id)) > 0),
    case_id text NOT NULL,
    execution_id text NOT NULL,
    parent_request_id text NOT NULL,
    parent_working_memory_version bigint NOT NULL CHECK (parent_working_memory_version >= 0),
    objective_fingerprint text NOT NULL CHECK (length(btrim(objective_fingerprint)) > 0),
    status text NOT NULL CHECK (status IN ('OPEN','INVESTIGATING','RESOLVED','REJECTED','ESCALATED','EXPIRED')),
    version bigint NOT NULL CHECK (version >= 0),
    opened_at timestamptz NOT NULL,
    deadline timestamptz NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (scope_id, case_id),
    CHECK (deadline > opened_at)
);
CREATE INDEX b2_impasse_execution_status_idx
    ON b2_impasse_case(scope_id, execution_id, status, deadline);
CREATE INDEX b2_impasse_parent_idx
    ON b2_impasse_case(scope_id, parent_request_id, opened_at DESC);
