# Release checklist — v0.1.0

This is a locally accepted release candidate, not an already published GitHub release. The Python package and API already identify themselves as version `0.1.0`.

Local acceptance completed on 2026-12-05: 53/53 checks passed, including a strict warning-free pytest run. See [validation evidence](validation.md). The repository has been initialized and pushed. Hosted run 47574517361 passed both jobs. A CI-only update addresses its Node.js 20 deprecation annotations; a successful rerun on the updated commit and release tagging remain pending.

## 1. Rebuild and validate — passed on 2026-12-05

The commands below are retained for reproducibility and for reruns after changes to code or dependencies. Run from the repository root. Stop unrelated lab experiments before running interruption demonstrations. Keep existing database volumes unless an intentional clean-room test is required.

```bash
docker compose up --build -d --wait
docker compose exec -T api pytest -m 'not e2e' -W error
make test-resilience
make compare
make demo-restart
make demo-db-outage
```

Required results:

- 27 pytest cases pass, 20 deselected, zero skipped, zero warnings and zero failures.
- All 20 durable scenarios pass their assertions.
- All four comparative scenarios pass, including the two-versus-one remote mutation contrast and the canonical artifact generation comparison.
- Both actual interruption demonstrations pass.

Record the new output, environment and date in [validation.md](validation.md). Do not label the release accepted if any check fails. Optional real LLM integration is not a release gate for the default simulator; disclose its untested status.

## 2. Initialize an independent repository — completed

The project may be located inside an existing parent Git checkout. Initialize a separate repository inside the project directory so that its initial commit and tag do not affect the parent.

```bash
cd /workspace/agent-queue-lab
git init -b main
git rev-parse --show-toplevel
git check-ignore -v .env
git status --short --untracked-files=all
git add -- .
git diff --cached --check
git diff --cached --stat
git diff --cached --name-only
```

Verify that the reported top-level path is the project directory, that `.env` is ignored, and that staged files contain no credentials, local logs, tokens, databases, generated caches or unrelated files. Review the staged diff and record acceptance evidence before committing.

```bash
git commit -m "Initial Agent Queue Lab release candidate"
```

## 3. Publish and verify CI — initial run passed

Create an empty GitHub repository named `agent-queue-lab` in the intended account or organization. Use an authenticated GitHub CLI session or the GitHub web interface. Review repository visibility before publishing.

If using the GitHub CLI from this independent project repository:

```bash
gh repo create agent-queue-lab --public --source=. --remote=origin --push
```

The example explicitly selects public visibility. Use it only when public publication is intended. If the repository already exists, configure its actual remote rather than creating another one.

Wait for the `Queue lab acceptance` workflow on the initial commit to complete successfully. Inspect its unit and PostgreSQL/resilience jobs. Fix any failures and repeat the validation before tagging.

## 4. Verify updated CI, tag and publish

The checkout and Python setup actions have been upgraded to v6. Commit these workflow and evidence changes, push them to the existing remote, and verify the resulting run before tagging. Do not initialize the repository or create the GitHub remote again.

Once the accepted commit has passed CI, record its SHA and the successful CI run in the validation evidence. Update the changelog and release status as appropriate, commit those documentation changes, and ensure the final commit passes CI.

```bash
git status --short
git rev-parse HEAD
git tag -a v0.1.0 -m "Agent Queue Lab v0.1.0"
git push origin main
git push origin v0.1.0
gh release create v0.1.0 --verify-tag --title "Agent Queue Lab v0.1.0" --notes-file docs/release-notes-v0.1.0.md
```

Publish only from a clean working tree and the intended repository. Do not reuse a pre-existing tag, force-push history or commit the local environment file. GitHub will provide source archives for the tag; there is no need to upload local database volumes.

## Release boundaries

- MIT-licensed educational companion, not a production service.
- Default simulator and mock remote require no external credentials.
- No production authentication, high availability or universal exactly-once guarantee.
- The optional LLM provider has not been validated against a real endpoint.
