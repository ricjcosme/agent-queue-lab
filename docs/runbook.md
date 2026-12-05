# Operator runbook

## Start and inspect

```sh
docker compose up --build -d --wait
docker compose ps
docker compose logs -f worker scheduler
curl -fsS http://localhost:8080/health
curl -fsS http://localhost:8080/metrics
```

Use the dashboard, or `docker compose exec -T api aql status WORKFLOW_UUID`, to inspect the canonical workflow state, attempts and external effect ledger.

## Inject failure before submitting

```sh
docker compose exec -T api aql submit --spec scenarios/duplicate-effect.json
```

The example arms a crash at `publish/after_remote`; approve the reviewed proposal before the publish task can run. For an automated, asserted version use `make demo-duplicate-effect`.

Supported boundaries and actions are defined in `faults.py`. `crash` calls `os._exit(73)` and relies on Compose restart policy; `pause` and `db_disconnect` stop heartbeats and sleep past the lease; `retry` raises a synthetic transient rate-limit error; `invalid` raises terminal failure; `lose_response` instructs the mock remote to commit before returning an ambiguous error. Fault consumption is durable and bounded. A crash between consuming a fault and executing it can prevent that injection; this is a lab mechanism, not a distributed failpoint guarantee.

## Reconcile a remote outcome manually

Read `effect_id` from the uncertain workflow. Inspect the independent remote record via the internal service:

```sh
docker compose exec -T api python -c 'import httpx,sys; print(httpx.get("http://mock-git:8090/inspect/"+sys.argv[1]).json())' EFFECT_UUID
```

Verify the correlation and request digest against the ledger. Only after independent verification of the committed result, record it:

```sh
docker compose exec -T api aql resolve WORKFLOW_UUID REMOTE_ID 'Verified unique remote record and matching payload digest'
```

The resolve command records an operator assertion, not a fresh remote mutation or an automatic verification of the evidence. It does not send the request again. If no authoritative outcome can be established, leave the effect uncertain. No unsafe force-retry or force-success command is supplied.

## Actual interruption

`make demo-restart` stops the lab services with persistent volumes and validates that earlier artifacts survive. `make demo-db-outage` stops the queue database while a worker is paused; the scheduler recovers after the database returns. These commands affect the entire current Compose project; do not run them when other lab experiments are active.

## Reset

`docker compose down` stops containers but preserves data. `docker compose down -v` **deletes both queue and remote data**. Use only for a deliberate clean lab reset. For ordinary restart, never remove volumes.
