
APPCTL ?= $(HOME)/homelab-platform/appctl

# Shared Mac development commands
.PHONY: local local-stop local-restart local-logs local-status local-reset
local local-stop local-restart local-logs local-status local-reset:
	"$(APPCTL)" $@ garmin-weight-input --checkout .
