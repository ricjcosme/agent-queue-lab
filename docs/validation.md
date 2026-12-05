# Validation evidence

## GitHub-hosted acceptance — 2026-12-05

Status: **success**. Both jobs passed on branch `main` after the initial repository push.

Evidence: operator-supplied output of `gh run watch --exit-status`.

- Workflow: Queue lab acceptance
- Run ID: `47574517361`
- Commit title: Initial Agent Queue Lab v0.1.0

| Job | Job ID | Duration | Result |
|---|---|---|---|
| postgres-and-resilience | 145844665461 | 3m 04s | Passed |
| unit | 145844665800 | 23s | Passed |

All scheduled build, test, comparative and interruption steps succeeded. The failure-only log collection step was correctly skipped, and cleanup succeeded. This provides independent hosted acceptance in addition to the local acceptance evidence below. Exact individual test counts and the commit SHA are not shown in the supplied hosted-run summary.

The run reported two non-blocking Node.js 20 deprecation annotations for `actions/checkout@v4` and `actions/setup-python@v5`. GitHub forced these actions to execute using Node.js 24. The workflow has subsequently been updated to `actions/checkout@v6` and `actions/setup-python@v6`, both using the Node.js 24 runtime. These are CI-only changes; application code and test behavior are unchanged. The updated workflow still needs a successful hosted run before tagging.

The recorded run can be inspected with:

```bash
gh run view 47574517361
gh run view 47574517361 --json headSha,conclusion,url
```

## Release-candidate acceptance — 2026-12-05

Status: **53/53 checks passed, zero failures, zero pytest warnings.** The local acceptance gate for v0.1.0 was satisfied. Subsequent hosted acceptance is recorded above.

Evidence: operator-supplied terminal transcript of the post-remediation rebuild and full acceptance run in `/workspace/agent-queue-lab`.

| Command | Result | Count |
|---|---|---:|
| `docker compose up --build -d --wait` | All five application images built; stack healthy; migration exited successfully | Prerequisite |
| `docker compose exec -T api pytest -m 'not e2e' -W error` | 27 passed, 20 deselected, 0 skipped, 0 warnings, 3.73 s | 27 |
| `make test-resilience` | All durable scenario assertions passed | 20 |
| `make compare` | All naive/durable comparison assertions passed | 4 |
| `make demo-restart` | Passed | 1 |
| `make demo-db-outage` | Passed | 1 |
| Total | Passed | 53 |

Environment: Linux, Python 3.13.18, pytest 9.2.0, pluggy 1.7.0, anyio 4.16.0. Compose uses PostgreSQL 17 for the queue and remote databases. The build resolved Python base image `sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7`; API image manifest-list digest was `sha256:5f00c49e2245025c8a34e30ff51a1bd84eb0f13bc2b42c0085d08fb11d22e20b`. These identify observed build outputs, not pinned dependencies. No Git commit identity or complete dependency lock was captured.

Both original warnings are absent under the strict warning-as-error run. All 20 durable scenarios reproduced the baseline final states and remote mutation counts listed below. Comparative assertions again established two remote records for the naive profile versus one for the durable profile, and stale generation 1 versus canonical generation 2 in the stale-worker comparison.

Selected workflow IDs for traceability in the operator's database:

| Scenario | Profile | Workflow ID |
|---|---|---|
| duplicate-effect | naive | `10548431-4ba4-4732-a588-120f3fe5dcd3` |
| duplicate-effect | durable | `f31671f5-2120-4b82-8317-afd8ca497132` |
| stale-worker | naive | `1dfcecb7-2354-4b0a-989a-a9f93e2826af` |
| stale-worker | durable | `b1d1f496-2d75-4544-b739-9ccf225e5290` |
| restart | durable | `226f7373-d05c-4231-99b8-e7c04b8d1aa4` |
| db-outage | durable | `d00e43c8-6512-49f2-8924-130f1f34beab` |

Both service interruption scripts passed after actual container stops and restarts. This is repeat acceptance on the existing Compose deployment with persistent volumes, not a clean-room installation, independent CI run or disaster recovery certification.

## Initial acceptance — 2026-12-05

Status: **53/53 checks passed**, zero failures, two test-infrastructure warnings.

Evidence: terminal output supplied by the project operator after running the commands below in the Docker Compose deployment at `/workspace/agent-queue-lab`. This is a record of the observed run, not a claim that the release-candidate changes made afterward have already passed.

Environment reported by pytest: Linux, Python 3.13.18, pytest 9.2.0, pluggy 1.7.0, anyio 4.16.0. The Compose configuration uses PostgreSQL 17 for both queue and remote databases. Exact image digests, installed dependency versions beyond those in the log, and Git commit identity were not captured.

| Command | Result | Count |
|---|---|---:|
| `make test` | Passed | 27 |
| `make test-resilience` | Passed | 20 |
| `make compare` | Passed | 4 |
| `make demo-restart` | Passed | 1 |
| `make demo-db-outage` | Passed | 1 |
| Total | Passed | 53 |

The total counts test cases and scenario runs, not individual assertions. The 20 e2e pytest items were deselected by `make test`; their corresponding scenarios were executed separately by `make test-resilience`.

### Unit, API and PostgreSQL integration tests

| Test file | Passed |
|---|---:|
| `tests/test_api.py` | 2 |
| `tests/test_effects.py` | 9 |
| `tests/test_model.py` | 9 |
| `tests/test_postgres.py` | 7 |
| Total | 27 |

Reported elapsed time: 3.61 seconds. All seven PostgreSQL integration tests executed; none were skipped.

### Durable resilience scenarios

All 20 scenario assertions passed. A failed, cancelled or attention-required workflow can be the correct outcome of a successful test.

| Scenario | Observed final workflow state | Remote mutations |
|---|---|---:|
| happy | succeeded | 1 |
| worker-crash | succeeded | 1 |
| stale-worker | succeeded | 1 |
| planner-crash | succeeded | 1 |
| duplicate-effect | succeeded | 1 |
| lost-response | succeeded | 1 |
| lookup-effect | succeeded | 1 |
| ambiguous-effect | needs_attention | 1 |
| lookup-absent | needs_attention | 0 |
| after-confirm | succeeded | 1 |
| dependency-race | succeeded | 1 |
| retry | succeeded | 1 |
| invalid | failed | 0 |
| retry-exhausted | failed | 0 |
| db-disconnect | succeeded | 1 |
| claim-budget | failed | 0 |
| cancel | cancelled | 0 |
| stale-approval | succeeded | 1 |
| research | succeeded | 1 |
| operator-reconcile | succeeded | 1 |

### Comparative scenarios

| Scenario | Profile | Observed/asserted outcome |
|---|---|---|
| duplicate-effect | naive | succeeded; 2 remote mutations |
| duplicate-effect | durable | succeeded; 1 remote mutation |
| stale-worker | naive | succeeded; 1 remote mutation; stale generation 1 artifact overwrites newer output |
| stale-worker | durable | succeeded; 1 remote mutation; generation 2 artifact remains canonical |

The canonical generation outcomes are inferred from the successful scenario assertions in `src/agent_queue/scenarios.py`, rather than separately printed artifact contents. Both profiles can report workflow success; only the durable profile preserves the intended invariants in these comparisons.

### Actual service interruption

- `make demo-restart`: all eight running services stopped; the Compose stack returned; recovery assertions passed.
- `make demo-db-outage`: the queue PostgreSQL container stopped and subsequently became healthy; recovery assertions passed.

The restart demonstration preserves existing artifacts across a service restart. It is not a disaster recovery or database failover test. The outage demonstration tests temporary loss of the queue database, not permanent storage loss.

## Release-candidate warning remediation

The initial acceptance run reported:

| Warning | Change |
|---|---|
| Starlette TestClient deprecation involving its HTTPX integration | API tests now call the application using `httpx.AsyncClient` with `httpx.ASGITransport`. No new package, dependency downgrade or warning filter is needed. The API has no custom lifespan startup/shutdown handler. |
| Pytest cache permission failure under `/app/.pytest_cache` | Disable the optional cache provider in `pyproject.toml`; no write access to the application directory is required. |

Both remediation changes were validated by the rebuilt release-candidate run documented above: all 27 selected pytest cases passed with `-W error`, without warnings. All subsequent scenarios and interruption demonstrations also passed.

## Outstanding verification

- Record the final release commit identity and publish the release tag.
- Confirm hosted CI succeeds after the Node.js 24 action upgrades.
- Optional real OpenAI-compatible LLM inference.
- Exact article-to-code paragraph mapping: the public article URL was inaccessible during preparation.
- Dependency/image locking and reproducibility beyond the documented version ranges.

Production security, database replication, disaster recovery, real GitHub publication by agents and general exactly-once execution are outside the lab's scope. See [guarantees and limitations](guarantees.md).
