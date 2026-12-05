COMPOSE ?= docker compose
AQL = $(COMPOSE) exec -T api aql
.PHONY: up down logs test test-unit test-resilience demo compare scenario
up:
	$(COMPOSE) up --build -d --wait

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f worker scheduler

test-unit:
	$(COMPOSE) run --rm --no-deps api pytest -m 'not integration and not e2e'

test:
	$(COMPOSE) exec -T api pytest -m 'not e2e'

test-resilience:
	$(AQL) scenario all

demo:
	$(AQL) scenario happy

compare:
	$(AQL) compare

scenario:
	$(AQL) scenario $(CASE)

demo-%:
	$(AQL) scenario $*

.PHONY: demo-restart demo-db-outage
# These deliberately interrupt the running lab's services.
demo-restart:
	bash scripts/recovery.sh restart

demo-db-outage:
	bash scripts/recovery.sh db-outage
