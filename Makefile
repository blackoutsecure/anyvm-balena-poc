.DEFAULT_GOAL := test
.PHONY: test test-core check

test-core:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
	ruby tests/validate_manifest.rb
	@for script in pocs/balena-actions-runner/*.sh; do bash -n "$$script" || exit; done

test: test-core
	$(MAKE) -C labs/freebsd test

check: test
	docker compose -f docker-compose.yml config -q
	docker compose -f examples/anyvm-two-guests.yml config -q
	docker compose -f labs/freebsd/docker-compose.yml -f labs/freebsd/docker-compose.hardware.yml config -q
	docker compose -f pocs/balena-actions-runner/docker-compose.yml config -q
