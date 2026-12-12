.PHONY: test

test:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
	ruby tests/validate_manifest.rb
	$(MAKE) -C labs/freebsd test
