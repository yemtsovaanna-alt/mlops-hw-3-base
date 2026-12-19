CONFIG ?= baseline
CONCURRENCY ?= 4
RUN_DIR ?= runs/$(shell date +%Y%m%d-%H%M%S)
NIMBUS_DOMAIN_PORT ?= 58001
NIMBUS_AGENT_PORT ?= 58002
export CONFIG
PYTHON ?= .venv/bin/python
.PHONY: up seed health down clean
up:
	python3 tools/dev_tokens.py
	docker compose up --build -d --wait
	$(PYTHON) tools/server.py start
seed:
	$(PYTHON) knowledge_db.py
health:
	docker compose exec -T db pg_isready -U nimbus -d nimbus
	curl -fsS http://127.0.0.1:$(NIMBUS_DOMAIN_PORT)/health
	curl -fsS http://127.0.0.1:$(NIMBUS_AGENT_PORT)/health
	@curl -fsS http://127.0.0.1:11434/api/tags >/dev/null && echo "Ollama available" || echo "Ollama unavailable"
down:
	$(PYTHON) tools/server.py stop
	docker compose down
clean:
	$(PYTHON) tools/server.py stop
	docker compose down -v

.PHONY: test validate summary package deps
deps:
	$(PYTHON) -m pip install -r requirements-retrieval.txt
validate:
	$(PYTHON) tools/validate_data.py
test: validate
	$(PYTHON) -m unittest discover -s tests -v
summary:
	$(PYTHON) tools/summary.py
package:
	$(PYTHON) tools/package.py

.PHONY: agent-api
agent-api:
	$(PYTHON) -m uvicorn agent_api:app --host 127.0.0.1 --port 58002

.PHONY: eval load switch release-check
eval:
	$(PYTHON) experiment.py $(CONFIG) --out $(RUN_DIR)/$(CONFIG).jsonl
load:
	$(PYTHON) load_run.py $(CONFIG) $(CONCURRENCY)
switch:
	$(PYTHON) tools/server.py restart
release-check:
	NIMBUS_TEST_INDEX=1 NIMBUS_TEST_STREAM=1 NIMBUS_TEST_MEMORY=1 NIMBUS_TEST_DOMAIN=1 $(MAKE) test
