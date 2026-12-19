# Extend, do not patch, the upstream Makefile. Its check target also runs
# host integration tests; those run separately in a clean EL10 VM.
.PHONY: rpm-go-test
rpm-go-test:
	$(GO) test -trimpath=false -v -tags "$(TAG_SQLITE3)" $(DEBUG) ./...
