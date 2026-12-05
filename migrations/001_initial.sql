CREATE TABLE tenants (
    id text PRIMARY KEY,
    max_running integer NOT NULL CHECK (max_running > 0),
    last_claimed_at timestamptz NOT NULL DEFAULT '1970-01-01 00:00:00+00'
);
CREATE TABLE workflows (
    id uuid PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenants(id),
    title text NOT NULL,
    profile text NOT NULL CHECK (profile IN ('durable','naive')),
    remote_mode text NOT NULL CHECK (remote_mode IN ('idempotent','lookup','opaque')),
    provider text NOT NULL CHECK (provider IN ('simulated','llm')),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','succeeded','failed','cancelled','needs_attention')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    deadline_at timestamptz NOT NULL,
    max_claims integer NOT NULL CHECK (max_claims > 0),
    claims_used integer NOT NULL DEFAULT 0 CHECK (claims_used >= 0)
);
CREATE TABLE tasks (
    id uuid PRIMARY KEY,
    workflow_id uuid NOT NULL REFERENCES workflows(id),
    task_key text NOT NULL,
    kind text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}',
    status text NOT NULL CHECK (status IN ('blocked','ready','running','retry_wait','succeeded','failed','cancelled','needs_attention')),
    generation bigint NOT NULL DEFAULT 0 CHECK (generation >= 0),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts integer NOT NULL DEFAULT 4 CHECK (max_attempts > 0),
    worker_id text,
    lease_until timestamptz,
    available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_error text,
    UNIQUE(workflow_id, task_key),
    UNIQUE(workflow_id,id),
    CHECK ((status = 'running') = (worker_id IS NOT NULL AND lease_until IS NOT NULL)),
    CHECK ((worker_id IS NULL) = (lease_until IS NULL))
);
CREATE INDEX tasks_claim ON tasks(workflow_id, available_at, created_at) WHERE status = 'ready';
CREATE INDEX tasks_lease ON tasks(lease_until) WHERE status = 'running';
CREATE TABLE dependencies (
    workflow_id uuid NOT NULL,
    task_id uuid NOT NULL,
    prerequisite_id uuid NOT NULL,
    PRIMARY KEY(task_id, prerequisite_id),
    FOREIGN KEY(workflow_id,task_id) REFERENCES tasks(workflow_id,id),
    FOREIGN KEY(workflow_id,prerequisite_id) REFERENCES tasks(workflow_id,id),
    CHECK(task_id <> prerequisite_id)
);
CREATE TABLE attempts (
    task_id uuid NOT NULL REFERENCES tasks(id),
    generation bigint NOT NULL,
    worker_id text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ended_at timestamptz,
    outcome text NOT NULL DEFAULT 'running' CHECK (outcome IN ('running','succeeded','retry','failed','expired','cancelled','needs_attention')),
    error text,
    PRIMARY KEY(task_id,generation)
);
CREATE TABLE artifacts (
    task_id uuid PRIMARY KEY REFERENCES tasks(id),
    generation bigint NOT NULL,
    body jsonb NOT NULL,
    digest text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE approvals (
    task_id uuid PRIMARY KEY REFERENCES tasks(id),
    proposal_digest text NOT NULL,
    approved_by text NOT NULL,
    approved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE effects (
    effect_id uuid PRIMARY KEY,
    task_id uuid NOT NULL REFERENCES tasks(id),
    effect_key text NOT NULL,
    request_digest text NOT NULL,
    request_body jsonb NOT NULL,
    state text NOT NULL CHECK (state IN ('prepared','confirmed','uncertain')),
    remote_id text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    confirmed_at timestamptz,
    UNIQUE(task_id,effect_key),
    CHECK ((state = 'confirmed') = (remote_id IS NOT NULL))
);
CREATE TABLE events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workflow_id uuid NOT NULL REFERENCES workflows(id),
    task_id uuid REFERENCES tasks(id),
    kind text NOT NULL,
    detail jsonb NOT NULL DEFAULT '{}',
    at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX events_workflow ON events(workflow_id,id);
CREATE TABLE faults (
    workflow_id uuid NOT NULL REFERENCES workflows(id),
    task_key text NOT NULL,
    point text NOT NULL,
    action text NOT NULL CHECK(action IN ('crash','pause','retry','invalid','lose_response','db_disconnect')),
    remaining integer NOT NULL CHECK(remaining >= 0),
    PRIMARY KEY(workflow_id,task_key,point)
);
