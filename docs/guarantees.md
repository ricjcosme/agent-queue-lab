# Guarantees and limitations

| Property | Mechanism | Boundary |
|---|---|---|
| Durable local state | PostgreSQL transactions and persistent volumes | No replication, backups, failover or disaster recovery provided |
| Atomic claim | Tenant/workflow/task locks, generation update and attempt insert | Execution may run multiple times |
| Fenced completion | Locked owner/generation/status/lease/deadline check | Cannot stop external computation or retract sent HTTP requests |
| Durable DAG | Atomic planner transaction, unique keys, dependency refresh | Fixed educational templates; no general arbitrary workflow editor |
| Canonical artifact | Insert-only in durable execution | The intentionally naive profile overwrites artifacts |
| Safe remote retries | Prepared ledger + stable key + idempotent remote constraint | Requires actual remote idempotency support and durable key retention |
| Lookup reconciliation | Match correlation and request digest | Zero/multiple/conflicting matches require operator action |
| Approval | Exact immutable proposal digest, approval artifact | No production identity/authentication; actor labels are self-reported |
| Retry budgets | Attempt limit, claim limit, deadline, capped backoff | No actual token/spend quota, no jitter, no provider-wide rate limiter |
| Cancellation | Reject new claims and durable completion; propagate state | In-flight external operations may already have committed |
| Tenant fairness | Cap running tasks and order least-recently-served tenants | No guaranteed weighted fairness or workload isolation |

## Threat model

The API, CLI and fault controls assume a trusted local operator. The API binds to loopback by default, while the independent mock service is internal to the Compose network. There is no user authentication, authorization, CSRF system, TLS, tenant security boundary, real secret manager, arbitrary code execution, or protection against hostile workers. No Docker socket is exposed to the API. Do not expose these services to the public internet. The lab does not claim production readiness.

The optional LLM provider may repeat inference after worker loss, consuming additional tokens. It stores accepted output as an artifact; it does not persist every intermediate token or inference invocation. It does not replay nondeterministic provider execution byte-for-byte. The mock remote service models capabilities by adapter mode, not by preventing an operator from inspecting its internal state.

## Exactly once

There is no general exactly-once guarantee across the queue and a remote service. At-least-once attempts plus a stable idempotency key and a downstream uniqueness constraint can yield one logical remote mutation in this lab. A remote lookup is only positive evidence when it returns one matching record. When its outcome cannot be established, the durable system surfaces `needs_attention` rather than guessing.
