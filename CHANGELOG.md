# Changelog

## [0.1.0] — locally accepted release candidate

Initial educational release of Agent Queue Lab.

### Added

- PostgreSQL-backed workflows, stable task/effect identities and atomic task claims.
- Concurrent workers, renewable leases, generation fencing and durable attempt history.
- Dependency graphs, atomic planner completion, persistent artifacts and approval by proposal digest.
- Retry classification, execution claim budgets, deadlines, cancellation and tenant concurrency limits.
- Independent mock Git service, effect ledger, idempotent retries, lookup reconciliation and operator handling of uncertain outcomes.
- Deliberately unsafe naive profile for comparison with the durable implementation.
- Deterministic software-team and research-team simulations, with optional OpenAI-compatible inference.
- Local dashboard, REST API, CLI and persisted-event metrics.
- Docker Compose deployment, 20 resilience scenarios, automated tests, service interruption scripts and GitHub Actions configuration.
- Architecture, guarantees, state-machine, runbook, article-companion and release documentation.

### Validation and release preparation

- Initial acceptance on 2026-12-05: 27 unit/API/PostgreSQL tests, 20 resilience scenarios, four comparisons and two interruption demonstrations passed.
- In the duplicate-effect comparison, naive execution created two remote records; durable execution created one.
- API tests migrated away from the deprecated Starlette TestClient integration to HTTPX ASGI transport.
- Pytest's on-disk cache provider disabled for unprivileged containers.

The rebuilt release candidate passed all 53 checks again on 2026-12-05. The strict pytest run passed 27 tests in 3.73 seconds without warnings; all resilience, comparison and interruption checks passed. The initial GitHub-hosted run (47574517361) passed both jobs. Updated checkout and Python setup actions to v6 for native Node.js 24 support; final CI verification and release tagging remain pending. See [validation evidence](docs/validation.md) and [release checklist](docs/release.md).
