#!/usr/bin/env bash
set -euo pipefail
dnf -y install dnf-plugins-core
dnf config-manager --set-enabled crb
dnf -y install epel-release
dnf -y install rpm-build rpm-sign gcc gcc-c++ make autoconf automake libtool \
  libuv-devel lz4-devel sqlite-devel libacl-devel libcap-devel libseccomp-devel \
  systemd systemd-devel lxc-devel golang gettext systemd-rpm-macros \
  python3 curl-minimal gnupg2 xz tar findutils diffutils shadow-utils patchelf
work=/build
top=$work/rpmbuild
mkdir -p "$top"/{SOURCES,SPECS,RPMS,SRPMS}
src_version=$VERSION
IFS=. read -r major minor patch <<< "$VERSION"
if [[ $minor != 0 && $patch == 0 ]]; then src_version="$major.$minor"; fi
archive=incus-$src_version.tar.xz
url=https://linuxcontainers.org/downloads/incus/$archive
recipe=/repo/packages/incus
curl --fail --location --retry 3 "$url" -o "$top/SOURCES/$archive"
curl --fail --location --retry 3 "$url.asc" -o "$top/SOURCES/$archive.asc"
gpg_home=$(mktemp -d)
trap 'rm -rf "$gpg_home"' EXIT
gpg --homedir "$gpg_home" --batch --import "$recipe/upstream.asc"
gpg --homedir "$gpg_home" --batch --status-fd 1 --verify \
  "$top/SOURCES/$archive.asc" "$top/SOURCES/$archive" > "$work/signature"
grep -Eq '^\[GNUPG:\] VALIDSIG 602F567663E593BCBD14F338C638974D64792D67 ' "$work/signature"
required=$(tar -xOf "$top/SOURCES/$archive" "incus-$src_version/go.mod" | awk '$1=="go" {print $2}')
# Use exactly the stable Go version declared by the verified source.
python3 - "$required" "$ARCH" <<'PY'
import hashlib,json,re,sys,urllib.request
version,arch=sys.argv[1:]
assert re.fullmatch(r'[0-9]+\.[0-9]+(?:\.[0-9]+)?',version)
arch={'x86_64':'amd64','aarch64':'arm64'}[arch]
with urllib.request.urlopen('https://go.dev/dl/?mode=json&include=all',timeout=120) as response:
    releases=json.load(response)
asset=next(f for r in releases if r['stable'] and r['version']=='go'+version for f in r['files'] if f['os']=='linux' and f['arch']==arch and f['kind']=='archive')
with urllib.request.urlopen('https://go.dev/dl/'+asset['filename'],timeout=120) as response:
    content=response.read()
assert hashlib.sha256(content).hexdigest()==asset['sha256']
open('/build/go.tar.gz','wb').write(content)
PY
mkdir -p /opt/controlnode-go
tar -xzf "$work/go.tar.gz" -C /opt/controlnode-go --strip-components=1
cp "$recipe"/{incus.service,upstream.asc} "$top/SOURCES/"
cp "$recipe/incus.spec" "$top/SPECS/"
# Put all selected version information into the SRPM itself.
sed -i "1i%global package_version $VERSION\n%global package_release $RELEASE\n%global source_version $src_version" "$top/SPECS/incus.spec"
if tar -tf "$top/SOURCES/$archive" > "$work/files" && grep -q "^incus-$src_version/cmd/lxd-to-incus/" "$work/files"; then
  sed -i '1i%global has_lxd_migrate 1' "$top/SPECS/incus.spec"
fi
useradd -m builder
chown -R builder:builder "$work"
runuser -u builder -- rpmbuild -ba --define "_topdir $top" --define "dist .el$EL_VERSION" "$top/SPECS/incus.spec"
# Test dependencies and installed executables on the actual target EL image.
mapfile -t rpms < <(find "$top/RPMS" -name '*.rpm')
test "${#rpms[@]}" -gt 0
dnf -y install "${rpms[@]}"
incus --version
incusd --version
incus-agent --version
systemd-analyze verify /usr/lib/systemd/system/incus.service
mkdir -p /output/RPMS /output/SRPMS
cp -r "$top/RPMS/." /output/RPMS/
cp -r "$top/SRPMS/." /output/SRPMS/
python3 - <<'PY'
import json,os
with open('/output/build-info.json','w') as f:
    json.dump(dict(package=os.environ['PACKAGE'],version=os.environ['VERSION'],release=int(os.environ['RELEASE']),el=os.environ['EL_VERSION'],arch=os.environ['ARCH']),f)
PY
chmod -R a+rX /output
