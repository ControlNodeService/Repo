%global debug_package %{nil}
%global _lto_cflags %{nil}
Name: incus
Version: %{package_version}
Release: %{package_release}%{?dist}
Summary: System container and virtual machine manager
License: Apache-2.0 AND LGPL-3.0-only AND BSD-2-Clause AND BSD-3-Clause AND MIT
URL: https://linuxcontainers.org/incus/
Source0: https://linuxcontainers.org/downloads/incus/incus-%{source_version}.tar.xz
Source1: incus.service
Source2: incus-%{source_version}.tar.xz.asc
Source3: upstream.asc
Source4: build-env.sh
Source5: rpm-check.mk
BuildRequires: gcc, gcc-c++, make, autoconf, automake, libtool
BuildRequires: pkgconfig(libuv), pkgconfig(liblz4), pkgconfig(sqlite3)
BuildRequires: pkgconfig(libacl), pkgconfig(libcap), pkgconfig(libseccomp), pkgconfig(libudev), pkgconfig(lxc) >= 6.0.0
BuildRequires: golang, gettext, systemd-rpm-macros, patchelf, tcl, jq, sqlite, iproute
Requires: iproute, attr, dnsmasq, iptables, nftables, ebtables, lxcfs, rsync, shadow-utils
Requires: squashfs-tools, tar, xdelta, xz, skopeo, lxc >= 6.0.0
Requires: (container-selinux >= 2.245.0 if selinux-policy)
Requires(pre): shadow-utils
%{?systemd_requires}

%description
Incus manages system containers and virtual machines via a REST API.
Includes the daemon, command-line client, guest agent, migration tools and
private shared raft and cowsql libraries built from the upstream tarball.

%prep
%setup -q -n incus-%{source_version}

%build
# No source patches or dependency updates. Refuse incomplete vendor archives.
test -d vendor/raft && test -d vendor/cowsql
test ! -e vendor/raft/.git && test ! -e vendor/cowsql/.git
. %{SOURCE4} %{_libdir}/incus
mkdir -p "$GOPATH" "$GOBIN"
# Record the application sources and dependency declarations before building.
find cmd internal shared vendor -type f \( -name '*.go' -o -name 'go.mod' -o -name 'go.sum' \) -print0 | sort -z | xargs -0 sha256sum > .rpm-source-checksums
sha256sum go.mod go.sum >> .rpm-source-checksums
# Both library compilation and Incus compilation use the upstream targets.
make %{?_smp_mflags} deps
make %{?_smp_mflags} build
for cmd in incus incusd incus-agent incus-migrate; do test -x "$GOBIN/$cmd"; done
"$GOBIN/incus" --version
"$GOBIN/incusd" --version
"$GOBIN/incus" completion bash > incus.bash
"$GOBIN/incus" completion zsh > incus.zsh
"$GOBIN/incus" completion fish > incus.fish
# Translations are optional, but never delete or patch an upstream source.
# If gettext rejects a catalog, record precisely which generated catalog is omitted.
: > translation-build-warnings.txt
if ! make build-mo; then
    for po in po/*.po; do
        if ! make -B "${po%.po}.mo"; then
            rm -f "${po%.po}.mo"
            echo "Upstream translation could not be compiled: $po" | tee -a translation-build-warnings.txt
        fi
    done
fi
test -n "$(find po -type f -name '*.mo' -print -quit)"
sha256sum --quiet -c .rpm-source-checksums

%install
install -d %{buildroot}%{_bindir} %{buildroot}%{_libdir}/incus
# Package upstream-built application commands; generation tools are build-only.
# Discover commands from the upstream source tree instead of fixing a binary list.
for dir in cmd/*; do
    name="$(basename "$dir")"
    case "$name" in generate-*) continue ;; esac
    if test -f ".rpm-bin/$name" && test -x ".rpm-bin/$name"; then
        install -m0755 ".rpm-bin/$name" "%{buildroot}%{_bindir}/$name"
    fi
done
for cmd in incus incusd incus-agent incus-migrate; do test -x "%{buildroot}%{_bindir}/$cmd"; done
cp -a vendor/raft/.libs/libraft.so.* vendor/cowsql/.libs/libcowsql.so.* %{buildroot}%{_libdir}/incus/
# libtool injects build-tree RUNPATHs when linking bundled shared libraries.
# Replace them with the installed private library directory, never suppress RPM checks.
find %{buildroot}%{_libdir}/incus -type f -name '*.so.*' -exec patchelf --set-rpath %{_libdir}/incus '{}' ';'
install -D -m0644 %{SOURCE1} %{buildroot}%{_unitdir}/incus.service
install -D -m0644 incus.bash %{buildroot}%{_datadir}/bash-completion/completions/incus
install -D -m0644 incus.zsh %{buildroot}%{_datadir}/zsh/site-functions/_incus
install -D -m0644 incus.fish %{buildroot}%{_datadir}/fish/vendor_completions.d/incus.fish
for mo in po/*.mo; do
  locale="$(basename "$mo" .mo)"
  install -D -m0644 "$mo" "%{buildroot}%{_datadir}/locale/$locale/LC_MESSAGES/incus.mo"
done
install -d -m0711 %{buildroot}%{_localstatedir}/lib/incus
install -d -m0700 %{buildroot}%{_localstatedir}/cache/incus %{buildroot}%{_localstatedir}/log/incus
mkdir -p bundled-licenses
find vendor -type f \( -iname 'LICENSE*' -o -iname 'COPYING*' -o -iname 'NOTICE*' \) -exec cp --parents '{}' bundled-licenses/ \;

%check
. %{SOURCE4} %{_libdir}/incus
# Upstream's own Go test selection, using the Makefile's detected build tags.
make -f Makefile -f %{SOURCE5} rpm-go-test
sha256sum --quiet -c .rpm-source-checksums

%pre
getent group incus-admin >/dev/null || groupadd -r incus-admin

%post
%systemd_post incus.service
%preun
%systemd_preun incus.service
%postun
%systemd_postun incus.service

%files
%license COPYING bundled-licenses
%doc AUTHORS README.md translation-build-warnings.txt
%{_bindir}/*
%{_libdir}/incus/
%{_unitdir}/incus.service
%{_datadir}/bash-completion/completions/incus
%{_datadir}/zsh/site-functions/_incus
%{_datadir}/fish/vendor_completions.d/incus.fish
%{_datadir}/locale/*/LC_MESSAGES/incus.mo
%dir %{_localstatedir}/lib/incus
%dir %{_localstatedir}/cache/incus
%dir %{_localstatedir}/log/incus
