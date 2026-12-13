APP := garmin-weight-input
APPCTL ?= $(HOME)/homelab-platform/appctl
deploy-dev live-dev sync-dev status-dev logs-dev rollback-dev:
	"$(APPCTL)" $(firstword $(subst -, ,$@)) $(APP) --ref "$(or $(REF),HEAD)"
deploy-prod status-prod logs-prod rollback-prod backup-prod:
	"$(APPCTL)" $(firstword $(subst -, ,$@)) $(APP) --env prod --ref "$(or $(REF),HEAD)"

RELEASE_ENV ?= dev
VENV ?= $(CURDIR)/.venv
RUFF = . "$(VENV)/bin/activate" && ruff check --isolated --select E4,E7,E9,F,I --exclude .venv

.PHONY: format-backend lint-backend release-dev
format-backend:
	$(RUFF) --fix .

lint-backend:
	$(RUFF) .

release-dev:
	"$(APPCTL)" release-dev $(APP) --ref "$(or $(REF),HEAD)"

# Shared Mac development commands
.PHONY: local local-stop local-restart local-logs local-status local-reset
local local-stop local-restart local-logs local-status local-reset:
	"$(APPCTL)" $@ garmin-weight-input --checkout .

.PHONY: frontend frontend-dev test test-frontend test-backend check-release
frontend/node_modules/.installed: frontend/package-lock.json frontend/package.json
	cd frontend && npm ci
	touch $@

frontend: frontend/node_modules/.installed
	cd frontend && npm run build

frontend-dev: frontend/node_modules/.installed
	cd frontend && npm start

local local-restart: frontend
test-frontend: frontend/node_modules/.installed
	cd frontend && npm test

test-backend:
	. "$(VENV)/bin/activate" && python -m pytest -q

test: test-backend test-frontend
check-release: lint-backend test frontend

.PHONY: auth-status auth-init auth-refresh auth-reauth
auth-status auth-init auth-refresh auth-reauth: export ENV ?= all
auth-status auth-init auth-refresh auth-reauth:
	@. .venv/bin/activate && python -m auth.manage $(@:auth-%=%) --env "$$ENV"
