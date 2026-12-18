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
BuildRequires: gcc, gcc-c++, make, autoconf, automake, libtool
BuildRequires: pkgconfig(libuv), pkgconfig(liblz4), pkgconfig(sqlite3)
BuildRequires: pkgconfig(libacl), pkgconfig(libcap), pkgconfig(libseccomp), pkgconfig(libudev), pkgconfig(lxc) >= 6.0.0
BuildRequires: golang, gettext, systemd-rpm-macros, patchelf
Requires: iproute, attr, dnsmasq, nftables, lxcfs, rsync, shadow-utils
Requires: squashfs-tools, tar, xdelta, xz, skopeo, lxc >= 6.0.0
Recommends: iptables, ebtables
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
export PATH=/opt/controlnode-go/bin:$PATH
export GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off GOFLAGS="-mod=vendor -trimpath"
root="$PWD"
pushd vendor/raft
autoreconf -fi
./configure --disable-static --libdir=%{_libdir}/incus
make %{?_smp_mflags}
popd
pushd vendor/cowsql
autoreconf -fi
PKG_CONFIG_PATH="$root/vendor/raft" ./configure --disable-static --libdir=%{_libdir}/incus
make %{?_smp_mflags} CFLAGS="-O2 -g -I$root/vendor/raft/include" LDFLAGS="-L$root/vendor/raft/.libs -Wl,-rpath,%{_libdir}/incus"
popd
export CGO_CFLAGS="-I$root/vendor/raft/include -I$root/vendor/cowsql/include"
export CGO_LDFLAGS="-L$root/vendor/raft/.libs -L$root/vendor/cowsql/.libs -Wl,-rpath,%{_libdir}/incus"
export CGO_LDFLAGS_ALLOW='(-Wl,-wrap,pthread_create)|(-Wl,-z,now)|(-Wl,-rpath,.*)'
export LD_LIBRARY_PATH="$root/vendor/raft/.libs:$root/vendor/cowsql/.libs"
mkdir -p bin
for cmd in incus incusd incus-user fuidshift incus-benchmark lxc-to-incus lxd-to-incus incus-simplestreams; do
    if test -d "cmd/$cmd"; then go build -tags libsqlite3 -o "bin/$cmd" "./cmd/$cmd"; fi
done
CGO_ENABLED=0 go build -tags agent,netgo -o bin/incus-agent ./cmd/incus-agent
CGO_ENABLED=0 go build -tags netgo -o bin/incus-migrate ./cmd/incus-migrate
bin/incus --version
bin/incusd --version
bin/incus completion bash > incus.bash
bin/incus completion zsh > incus.zsh
bin/incus completion fish > incus.fish
rm -f po/zh_Hans.po po/zh_Hant.po
make build-mo

%install
install -d %{buildroot}%{_bindir} %{buildroot}%{_libdir}/incus
install -m0755 bin/* %{buildroot}%{_bindir}/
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
%doc AUTHORS README.md
%{_bindir}/incus*
%{_bindir}/fuidshift
%{_bindir}/lxc-to-incus
%{?has_lxd_migrate:%{_bindir}/lxd-to-incus}
%{_libdir}/incus/
%{_unitdir}/incus.service
%{_datadir}/bash-completion/completions/incus
%{_datadir}/zsh/site-functions/_incus
%{_datadir}/fish/vendor_completions.d/incus.fish
%{_datadir}/locale/*/LC_MESSAGES/incus.mo
%dir %{_localstatedir}/lib/incus
%dir %{_localstatedir}/cache/incus
%dir %{_localstatedir}/log/incus
