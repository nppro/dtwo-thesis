# ══════════════════════════════════════════════════════════════════
# DTWO — Docker Environment Manager
# Usage:  make <target>
# Run `make help` to list all available targets.
# ══════════════════════════════════════════════════════════════════

# ── Internal helpers ───────────────────────────────────────────────
# compose(env) — DRY macro holding all docker compose flags.
# Adding a new target requires only two lines.
define compose
	docker compose -f docker-compose.yml -f docker-compose.$(1).yml --env-file .env.$(1)
endef

# ── Dev ────────────────────────────────────────────────────────────
.PHONY: dev
dev:                        ## Start dev environment (hot-reload, pgAdmin on)
	$(call compose,dev) up --build -d

.PHONY: dev-down
dev-down:                   ## Stop dev (data preserved)
	$(call compose,dev) down
	@echo "Volume dtwo_pgdata_dev preserved."

.PHONY: dev-logs
dev-logs:                   ## Stream dev logs
	$(call compose,dev) logs -f

.PHONY: dev-ps
dev-ps:                     ## Show running dev containers
	$(call compose,dev) ps

.PHONY: dev-reset
dev-reset:                  ## ⚠ DELETE all dev data and restart fresh
	@echo "WARNING: This will permanently delete dtwo_pgdata_dev."
	@read -p "Type 'yes' to confirm: " c && [ "$$c" = "yes" ]
	$(call compose,dev) down -v
	$(call compose,dev) up --build -d

# ── Staging ────────────────────────────────────────────────────────
.PHONY: staging
staging:                    ## Start staging environment
	$(call compose,staging) up --build -d

.PHONY: staging-down
staging-down:               ## Stop staging (data preserved)
	$(call compose,staging) down
	@echo "Volume dtwo_pgdata_staging preserved."

.PHONY: staging-logs
staging-logs:               ## Stream staging logs
	$(call compose,staging) logs -f

.PHONY: staging-ps
staging-ps:                 ## Show running staging containers
	$(call compose,staging) ps

.PHONY: staging-pgadmin
staging-pgadmin:            ## Start staging with pgAdmin enabled
	$(call compose,staging) --profile debug up --build -d

.PHONY: staging-reset
staging-reset:              ## ⚠ DELETE all staging data and restart fresh
	@echo "WARNING: This will permanently delete dtwo_pgdata_staging."
	@read -p "Type 'yes' to confirm: " c && [ "$$c" = "yes" ]
	$(call compose,staging) down -v
	$(call compose,staging) up --build -d

# ── Production ─────────────────────────────────────────────────────
.PHONY: prod-check
prod-check:                 ## Verify .env.production exists before deploying
	@test -f .env.production || \
	  (echo "ERROR: .env.production not found." && \
	   echo "Copy .env.production.example → .env.production and fill secrets." && \
	   exit 1)
	@echo ".env.production found — proceeding with production deploy"
	$(call compose,production) up --build -d

.PHONY: prod
prod:                       ## Start production environment (no pre-flight check)
	$(call compose,production) up --build -d

.PHONY: prod-down
prod-down:                  ## Stop production (data preserved)
	$(call compose,production) down
	@echo "Volume dtwo_pgdata_production preserved."

.PHONY: prod-logs
prod-logs:                  ## Stream production logs
	$(call compose,production) logs -f

.PHONY: prod-ps
prod-ps:                    ## Show running production containers
	$(call compose,production) ps

.PHONY: prod-reset
prod-reset:                 ## ⚠ DELETE all production data and restart fresh
	@echo "WARNING: This will permanently delete dtwo_pgdata_production."
	@read -p "Type 'yes' to confirm: " c && [ "$$c" = "yes" ]
	$(call compose,production) down -v
	$(call compose,production) up --build -d

# ── Cross-environment utilities ────────────────────────────────────
.PHONY: status
status:                     ## Show all DTWO containers across all environments
	@docker ps --filter "name=dtwo" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

.PHONY: volumes
volumes:                    ## List all DTWO named volumes
	@docker volume ls --filter "name=dtwo_pgdata"

.PHONY: help
help:                       ## Show this help message
	@grep -E '^[a-zA-Z_-]+:.*##' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*##"}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

.DEFAULT_GOAL := help
