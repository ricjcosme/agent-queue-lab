# Agent Queue Lab

**Break your agents. Not your workflows.**

An executable companion to [Designing a multi-agent task queue that survives failures](https://www.ai-infra-link.com/designing-a-multi-agent-task-queue-that-survives-failures/). This repository demonstrates how a PostgreSQL-backed multi-agent workflow recovers from interrupted execution, stale workers, repeated requests and ambiguous remote outcomes. It is an educational lab, not a production queue or a general-purpose agent framework.

## Validation

The initial acceptance run on 5 December 2026 passed all **53 of 53 checks**: 27 unit/API/PostgreSQL tests, 20 resilience scenarios, four naive-versus-durable comparisons and two actual service interruption demonstrations. In the duplicate-effect comparison, the naive profile created two remote records and the durable profile created one. In the stale-worker comparison, only the durable profile preserved the newer generation's canonical artifact.

After addressing both test-infrastructure warnings and rebuilding the images, the v0.1.0 release candidate passed all 53 checks again on 5 December 2026, including a strict pytest run with `-W error` and no warnings. Local acceptance and the initial GitHub-hosted acceptance run (47574517361) both passed. The CI action versions have since been updated to address Node.js runtime deprecation annotations; the updated workflow must pass before release tagging. See [validation evidence](docs/validation.md) and [release checklist](docs/release.md).

## Start the lab

Requirements: Docker with Compose v2 (`up --wait` support), and optionally Make and Bash for the demonstrations. No LLM account or API keys are needed. All runtime state is local.

```sh
cp .env.example .env
docker compose up --build -d --wait
```

Open <http://localhost:8080> (or the configured `LAB_PORT`). Submit a workflow, select it, inspect the task and attempt history, review the proposal, then explicitly approve its digest. The mock Git service records a pull request in a separate PostgreSQL instance; nothing is published to GitHub.

```sh
make demo                  # automated happy path, including approval
make demo-worker-crash     # kill a worker after it claims a task
make demo-stale-worker     # lease expires while old worker is paused
make demo-duplicate-effect # crash after remote commit, before local confirmation
make demo-ambiguous-effect # no remote reconciliation capability
make compare               # naive vs durable: duplicate effect and stale write
```

Without Make: `docker compose exec -T api aql scenario worker-crash`.

> Scenarios create unique tenants/workflows and retain audit history. They can take several lease periods. The automated scenario runner acts as the human approver for test purposes. Run them with at least three worker replicas and without other disruptive scenarios running concurrently.

## Architecture

```mermaid
flowchart TD
  CLI[CLI / dashboard] --> API[FastAPI]
  API --> PG[(Queue PostgreSQL)]
  S[Scheduler] --> PG
  W1[Worker A] --> PG
  W2[Worker B] --> PG
  W3[Worker C] --> PG
  W1 --> G[Mock Git HTTP API]
  W2 --> G
  W3 --> G
  G --> R[(Independent remote PostgreSQL)]
  W1 -. optional .-> LLM[OpenAI-compatible LLM]
  W2 -. optional .-> LLM
```

The queue database owns workflow/task state, attempt history, dependency edges, artifacts, approvals, effect records and audit events. Workers are replaceable processes. The scheduler recovers leases and releases delayed tasks. The remote service deliberately has a separate durable commit boundary.

A deterministic planner creates the graph atomically with its completion. Development and testing branches are independently executable; review waits for both. Publication waits for approval of the exact review artifact digest.

```mermaid
flowchart TD
  P[Planner] --> D[Developer]
  P --> T[Test agent]
  D --> R[Reviewer]
  T --> R
  R --> A[Human approval]
  A --> X[Publish agent]
```

The default agents generate small deterministic Python artifacts. The simulated reviewer does not execute generated code or pretend to run tests. A second template produces synthetic research findings. Neither is intended to perform real software engineering or factual research by itself.

## Why two execution profiles?

| Scenario | Naive expected result | Durable expected result |
|---|---|---|
| Remote mutation succeeds; worker crashes | Two remote records | One remote record with idempotent remote |
| Old worker resumes after lease expiry | Stale artifact overwrites canonical result | Old attempt rejected; latest artifact remains |
| Remote responds with ambiguous error | Retry can repeat mutation | Idempotent retry, lookup, or quarantine |

Naive mode is intentionally broken at the mutation/acknowledgement boundaries. It still uses the shared durable claim machinery so the comparison isolates those safety differences. Do not expose it to real write APIs.

## Failure scenarios

```sh
docker compose exec -T api aql scenario list
make test-resilience       # all 20 API-driven scenarios
make demo-restart          # actual stop/start of the Compose services
make demo-db-outage        # actual queue database service interruption
```

| Scenario | Assertion |
|---|---|
| `happy` | Workflow succeeds; one remote mutation |
| `worker-crash` | Expired lease is recovered |
| `stale-worker` | Stale completion is rejected |
| `planner-crash` | No duplicate child tasks or edges |
| `duplicate-effect` | One remote record despite a crash |
| `lost-response` | Remote idempotency resolves ambiguous success |
| `lookup-effect` | Existing remote result is discovered without resending |
| `ambiguous-effect` | Opaque outcome is quarantined |
| `lookup-absent` | No matching remote record is not proof of non-execution |
| `after-confirm` | Previously confirmed effect is replayed locally |
| `dependency-race` | Join releases once; DB tests additionally race concurrent completions |
| `retry` | Transient failure recovers |
| `invalid` | Invalid output fails terminally |
| `retry-exhausted` | Attempt budget is enforced |
| `db-disconnect` | Simulated loss of heartbeat yields recovery |
| `claim-budget` | Workflow claim budget is enforced |
| `cancel` | Downstream work is cancelled |
| `stale-approval` | Mismatched digest is rejected |
| `research` | Alternate task graph completes |
| `operator-reconcile` | Operator records independent evidence without repeating the mutation |

`scenario` exits nonzero when an invariant fails. The restart scripts stop services in this Compose project; do not run them against a production installation. `db-disconnect` simulates a pause of queue traffic; `demo-db-outage` really stops the database container.

## Inspect and control

```sh
docker compose exec -T api aql submit --spec examples/software-team.json
docker compose exec -T api aql list
docker compose exec -T api aql status WORKFLOW_UUID
docker compose exec -T api aql proposal WORKFLOW_UUID
docker compose exec -T api aql approve WORKFLOW_UUID PROPOSAL_DIGEST
docker compose exec -T api aql cancel WORKFLOW_UUID
docker compose exec -T api aql quota software-team 1
```

The dashboard exposes fault injection and task history. `/docs` exposes the HTTP API; `/metrics` exposes Prometheus-format metrics. Active worker count represents workers currently holding a valid lease, not all idle replicas. Lease and effect events are durable database records.

For an uncertain publication, inspect independent evidence before resolving it. The lab's mock remote inspection endpoint is available only inside the Compose network. See [runbook](docs/runbook.md).

## Optional real inference

Set `LLM_BASE_URL` to an OpenAI-compatible API root (including `/v1` where required), `LLM_MODEL`, and optionally `LLM_API_KEY` in `.env`, then recreate workers with `docker compose up -d`. Submit with `--provider llm`. Planner topology and publication remain deterministic; the provider replaces developer, tests, research and review/synthesis output. LLM output is untrusted data and is never executed. Selecting an external model may incur charges and sends workflow inputs to that provider. The default simulator is fully local.

## Tests

```sh
make test-unit             # unit tests, no DB required
make test                  # unit and PostgreSQL integration tests
make test-resilience       # running stack acceptance
make compare               # expected unsafe/safe contrast
```

To rerun the complete release gate after modifying source or tests, rebuild the images first (`docker compose up --build -d --wait`), then follow the [release checklist](docs/release.md). Running tests inside an existing container without rebuilding may exercise older code.

Integration tests create isolated temporary PostgreSQL schemas. With a local Python 3.13 environment: `pip install '.[test]'`, then `pytest -m 'not integration and not e2e'`. The database integration tests additionally require `TEST_DATABASE_URL` (or `DATABASE_URL`) with schema creation permissions and the migration files in the working directory.

## Design notes

- [Article-to-code map](docs/article-companion.md)
- [Architecture and transaction boundaries](docs/architecture.md)
- [State machine](docs/state-machine.md)
- [Guarantees and limitations](docs/guarantees.md)
- [Operator runbook](docs/runbook.md)
- [Validation evidence](docs/validation.md)
- [Release checklist](docs/release.md)
- [Changelog](CHANGELOG.md)

This lab demonstrates at-least-once attempts and fenced local commits, not universal exactly-once execution. It does not provide production authentication, PostgreSQL replication, disaster recovery, real GitHub writes, real sandboxed code execution, or monetary LLM budgets. See [validation status](docs/validation.md) for what has actually been run.

## License

MIT. See [LICENSE](LICENSE).
