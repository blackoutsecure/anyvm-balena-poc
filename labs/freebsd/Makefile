.PHONY: test build integration runtime-guards state-backup state-restore

test:
	bash tests/config-smoke.sh
	bash tests/container-config-smoke.sh
	bash tests/runtime-config-smoke.sh
	bash tests/health-smoke.sh
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests

build:
	docker buildx build --platform linux/amd64 --load \
		--tag freebsd-balenaos-poc:local -f Dockerfile ../..

integration:
	bash tests/integration-smoke.sh

runtime-guards:
	bash tests/base-image-guard-smoke.sh
	bash tests/pid-identity-smoke.sh
	bash tests/startup-signal-smoke.sh
	bash tests/unexpected-exit-smoke.sh
	bash tests/watchdog-smoke.sh
	bash tests/corrupt-overlay-smoke.sh
	bash tests/stale-overlay-smoke.sh

state-backup:
	bash scripts/state.sh backup

state-restore:
	bash scripts/state.sh restore
