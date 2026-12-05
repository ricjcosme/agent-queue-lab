# Architecture and transaction boundaries

## Data model

`migrations/001_initial.sql` defines tenants, workflows, tasks, dependencies, attempts, artifacts, approvals, effects, events and armed faults. Tasks have stable UUIDv5 identities derived from workflow identity and semantic task keys. Effects have stable UUIDv5 identities derived from task identity and effect keys. An attempt is identified by `(task_id, generation)`; attempts are not tasks.

## Claim

`Store.claim()` runs one database transaction. Select an eligible tenant with `FOR UPDATE SKIP LOCKED`, ordered by last service. Lock one eligible workflow, recheck tenant concurrency, select a ready task, increment its generation and attempt count, record the owner and lease, increment workflow claim usage, and insert the attempt and event. Commit before computation. Claims serialize inside a tenant because of quota enforcement. Different tenants can claim concurrently. A skipped lock is not an empty queue; poll again.

## Lock ordering

All task, artifact, effect, approval and dependency mutations acquire the workflow row first and then the task row if necessary. Claims additionally acquire the tenant row first. Other workflow mutations never acquire a tenant row. Workflow locking makes dependency release and planning transactions simple and prevents concurrent join completion from losing an edge. It trades throughput inside a workflow for understandable correctness.

## Lease and generation

A background thread renews the lease while a worker computes. Lease validity is checked against the PostgreSQL clock, not the worker wall clock. Each durable commit verifies active workflow, task running status, current generation, matching owner, valid lease and workflow deadline under the workflow lock. This locked check is the transition's linearization point. The scheduler closes expired attempts, requeues eligible tasks or marks them terminal, and releases due retries. A stale worker can still execute computation; it cannot commit a durable result. External systems cannot be fenced by the local database lock alone.

## Dependency graph

Planning inserts all child tasks and edges and the planner artifact in one transaction. A crash before commit leaves no partial graph. A crash after commit leaves the planner succeeded and children durable. The graph is validated as acyclic and references known prerequisites; composite foreign keys prevent cross-workflow edges. The refresh operation releases blocked tasks only after all prerequisites succeed and recursively cancels descendants of failure/cancellation.

## Remote effect boundary

Publication persists a prepared effect and request digest before making a remote HTTP request. The mock Git service commits to its independent PostgreSQL instance. The worker confirms the effect in the queue DB and separately completes its task. The separation is intentional: it permits failures between each boundary.

- Idempotent mode: repeat with the same stable key and immutable request; a unique remote constraint prevents duplicates.
- Lookup mode: reconcile a unique matching remote record; a missing record is not proof that an old request will never commit. Quarantine rather than blindly resend.
- Opaque mode: after the first ambiguous attempt, quarantine. An operator must establish the outcome independently.
- Confirmed local effect: replay its receipt without contacting the remote service again.

The naive profile does not use a durable effect ledger and permits stale completion. It is a controlled counterexample, not an alternative production configuration.

## Fairness and resource limits

Tenant concurrency is bounded by the tenant row and running count. Least-recently-served tenant ordering provides coarse round-robin fairness. It is not a weighted scheduler or strict latency guarantee. Each task has a maximum attempt count, each workflow a claim budget and absolute deadline. An initial submission does not change an existing tenant quota; use the quota endpoint. The budget counts execution claims, not tokens or monetary spend.

## Runtime

One FastAPI service, one scheduler, three worker replicas, queue PostgreSQL and a mock remote API plus independent remote PostgreSQL. All queue and remote database volumes persist across container restarts. Workers poll and use short-lived database connections rather than a production connection pool. A dashboard polls the read-only snapshot API; its metrics summarize persisted state.
