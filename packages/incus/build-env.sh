# Shared environment for the unmodified upstream Makefile.
# Sourced from the extracted, verified release by rpmbuild.
export PATH="/opt/controlnode-go/bin:$PATH"
export GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off GOFLAGS="-mod=vendor -trimpath"
export INCUS_OFFLINE=1
export GOPATH="$PWD/.rpm-gopath" GOBIN="$PWD/.rpm-bin"
export PATH="$GOBIN:$PATH"
# Use the dependency directories selected by Incus's release Makefile.
export CGO_CFLAGS="-I$PWD/vendor/raft/include -I$PWD/vendor/cowsql/include"
export CGO_LDFLAGS="-L$PWD/vendor/raft/.libs -L$PWD/vendor/cowsql/.libs -Wl,-rpath,$1"
export CGO_LDFLAGS_ALLOW='(-Wl,-wrap,pthread_create)|(-Wl,-z,now)|(-Wl,-rpath,.*)'
export LD_LIBRARY_PATH="$PWD/vendor/raft/.libs:$PWD/vendor/cowsql/.libs"
