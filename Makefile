
APPCTL ?= $(HOME)/homelab-platform/appctl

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
	. .venv/bin/activate && pytest -q

test: test-backend test-frontend
check-release: test frontend

.PHONY: auth-status auth-init auth-refresh auth-reauth
auth-status auth-init auth-refresh auth-reauth: export ENV ?= all
auth-status auth-init auth-refresh auth-reauth:
	@. .venv/bin/activate && python -m auth.manage $(@:auth-%=%) --env "$$ENV"
