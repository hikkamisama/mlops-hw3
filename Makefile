PYTHON ?= $(shell command -v python3.11 || find "$$HOME/.pyenv/versions" -path '*/3.11.*/bin/python3.11' 2>/dev/null | head -1)
PY = .venv/bin/python
RUN = . ./scripts/env.sh && $(PY)
CONFIG ?= baseline
CONCURRENCY ?= 4
export CONFIG

.PHONY: setup up infra seed health test eval load dev down clean switch rebuild container check
.venv/ready: requirements.txt
	@test -n "$(PYTHON)" || (echo 'Set PYTHON=/path/to/python3.11' && exit 1)
	$(PYTHON) -m venv .venv
	$(PY) -m pip install -r requirements.txt
	touch $@
setup: .venv/ready
	$(PY) scripts/init.py
	$(PY) scripts/weights.py
infra: setup
	docker compose up --wait -d --build domain jaeger
up: infra
	$(RUN) scripts/server.py start
container: infra
	$(PY) scripts/server.py stop
	docker compose --profile container up -d --wait agent
switch: setup
	$(RUN) scripts/server.py start
health:
	$(RUN) -m scripts.client health
seed:
	$(RUN) -m scripts.seed
rebuild:
	$(RUN) -m scripts.seed rebuild
test: infra
	$(RUN) -m scripts.seed
	$(PY) tools/validate_data.py
	$(RUN) -m pytest -q
eval dev:
	$(RUN) -m evaluation.bench $@ $(CONFIG) $(if $(OUT),--out $(OUT))
load:
	$(RUN) -m evaluation.bench load $(CONFIG) --concurrency $(CONCURRENCY) $(if $(OUT),--out $(OUT))
down:
	@if test -f .cache/worker.pid; then $(PY) scripts/server.py stop; fi
	docker compose --profile container down
clean: down
	docker compose --profile container down -v
check:
	$(PY) -m evaluation.score

.PHONY: release evidence
release: test check
evidence:
	$(RUN) -m evaluation.evidence

.PHONY: rollout
rollout:
	$(RUN) -m scripts.rollout
