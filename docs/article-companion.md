# Article-to-code map

Companion to [Designing a multi-agent task queue that survives failures](https://www.ai-infra-link.com/designing-a-multi-agent-task-queue-that-survives-failures/). This map is organized by the project specification derived from the post, not a verbatim reconstruction of article headings. The article URL could not be fetched in the creation environment; exact paragraph-by-paragraph verification remains outstanding.

| Principle | Implementation | Verification |
|---|---|---|
| Logical work vs attempts | `model.py`, migration, `Store.claim` | `test_stable_identity_and_digest`, `worker-crash` |
| Atomic ownership | `Store.claim` | `test_atomic_claim_and_dependency_join` |
| Leases and fencing | `Store.heartbeat`, `_owned`, `Store.tick` | `test_stale_worker_rejected_and_artifact_immutable`, `stale-worker` |
| Retries and limits | `_stop`, `retry_delay`, `Store.tick` | `retry`, `invalid`, `retry-exhausted`, `claim-budget` |
| Persistent effect intent | `Store.prepare_effect`, `effects.publish` | `test_effect_ledger_immutable_payload_and_fencing` |
| Ambiguous side effects | `effects.publish`, `mock_git.py` | `lost-response`, `lookup-effect`, `lookup-absent`, `ambiguous-effect` |
| Operator intervention | `Store.resolve` | `operator-reconcile`, `test_uncertain_effect_needs_operator` |
| Dependency joins and atomic spawning | `Store.complete`, `_refresh` | `planner-crash`, `dependency-race`, concurrency integration test |
| Durable outputs and approval | `artifacts`, `Store.approve` | `stale-approval`, `test_approval_binds_proposal` |
| Cancellation | `Store.cancel` | `cancel`, `test_cancellation_and_claim_budget` |
| Concurrency and fairness | `Store.claim`, `set_quota` | `test_tenant_cap_and_fairness` |
| Observability | `events`, `/metrics`, dashboard | persisted event/attempt assertions |
| Restart recovery | Compose volumes, scheduler | `make demo-restart`, `make demo-db-outage` |
| Unsafe implementation contrast | naive profile | `make compare` |

The initial acceptance run exercised every listed verification group. See [validation evidence](validation.md) for observed outcomes and the remaining release-candidate checks.

The best reading order is to run `make demo`, inspect the task graph and attempt history, then run `make compare` and the opaque-effect scenario. Read the corresponding transaction in `store.py` and the assertion in `scenarios.py` or `tests/test_postgres.py`. The point is to connect a guarantee to a specific transaction, a failure window and an observable invariant.
