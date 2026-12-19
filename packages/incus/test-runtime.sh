#!/usr/bin/env bash
# Run the packaged Incus, not an upstream/development binary, in a clean EL10 VM.
# No repository credentials, signing keys, or host mounts are passed to the VM.
set -euo pipefail
out=$(realpath "$1")
recipe_dir=$(cd "$(dirname "$0")" && pwd)
[[ $EL_VERSION == 10 && $(uname -m) == "$ARCH" ]]
work=$(mktemp -d)
cleanup() {
    local status=$?
    if [[ -s "$work/qemu.pid" ]]; then
        kill "$(cat "$work/qemu.pid")" 2>/dev/null || true
    fi
    if (( status != 0 )); then
        echo "::group::EL10 VM serial log"
        tail -n 200 "$work/serial.log" 2>/dev/null || true
        echo "::endgroup::"
    fi
    rm -rf "$work"
    exit "$status"
}
trap cleanup EXIT
sudo apt-get update
case "$ARCH" in
    x86_64)
        sudo apt-get install -y --no-install-recommends qemu-system-x86 qemu-utils ovmf cloud-image-utils openssh-client gnupg
        qemu=qemu-system-x86_64
        machine=q35
        code=/usr/share/OVMF/OVMF_CODE_4M.fd
        vars=/usr/share/OVMF/OVMF_VARS_4M.fd
        ;;
    aarch64)
        sudo apt-get install -y --no-install-recommends qemu-system-arm qemu-utils qemu-efi-aarch64 cloud-image-utils openssh-client gnupg
        qemu=qemu-system-aarch64
        machine=virt,gic-version=3
        code=/usr/share/AAVMF/AAVMF_CODE.fd
        vars=/usr/share/AAVMF/AAVMF_VARS.fd
        ;;
    *) exit 1 ;;
esac
cd "$work"
# Trust only the documented AlmaLinux 10 signing identity.
repo=https://repo.almalinux.org/almalinux
url=$repo/10/cloud/$ARCH/images
fetch() { curl --proto '=https' --proto-redir '=https' --fail --location --retry 3 --connect-timeout 30 "$1" -o "$2"; }
fetch "$repo/RPM-GPG-KEY-AlmaLinux-10" alma.asc
fetch "$url/CHECKSUM" CHECKSUM
fetch "$url/CHECKSUM.asc" CHECKSUM.asc
install -d -m0700 "$work/gnupg"
export GNUPGHOME="$work/gnupg"
gpg --batch --import alma.asc
fingerprint=$(gpg --batch --with-colons --list-keys | awk -F: '$1=="fpr" {print $10;exit}')
[[ $fingerprint == EE6DB7B98F5BF5EDD9DA0DE5DEE5C11CC2A1E572 ]]
gpg --batch --status-fd 1 --verify CHECKSUM.asc CHECKSUM > signature
grep -E '^\[GNUPG:\] VALIDSIG .*' signature | grep -q "$fingerprint"
# Accept either the latest alias or the latest dated GenericCloud file from the signed list.
read -r hash image < <(python3 - "$ARCH" <<'PY'
import re, sys
from pathlib import Path
arch = re.escape(sys.argv[1])
name_re = re.compile(r'AlmaLinux-10-GenericCloud-(?:latest|10\.[0-9]+-[0-9]{8}\.[0-9]+)\.' + arch + r'\.qcow2')
entries = {}
for line in Path('CHECKSUM').read_text().splitlines():
    m = re.fullmatch(r'SHA256 \(([^)]+)\) = ([a-fA-F0-9]{64})', line.strip())
    if m:
        name, digest = m.groups()
    else:
        m = re.fullmatch(r'([a-fA-F0-9]{64})\s+\*?(\S+)', line.strip())
        if not m:
            continue
        digest, name = m.groups()
    if name_re.fullmatch(name):
        entries[name] = digest.lower()
if not entries:
    raise SystemExit('No AlmaLinux 10 GenericCloud SHA256 in signed CHECKSUM')
name = next((n for n in entries if '-latest.' in n), None)
if not name:
    name = max(entries, key=lambda n: tuple(map(int, re.search(r'10\.(\d+)-(\d{8})\.(\d+)', n).groups())))
print(entries[name], name)
PY
)
fetch "$url/$image" "$image"
printf '%s  %s\n' "$hash" "$image" | sha256sum -c -
qemu-img resize "$image" +12G
cp "$vars" vars.fd
ssh-keygen -q -t ed25519 -N '' -f "$work/ssh-key"
cat > user-data <<EOF
#cloud-config
users:
  - default
ssh_authorized_keys:
  - $(cat "$work/ssh-key.pub")
ssh_pwauth: false
EOF
printf 'instance-id: controlnode-rpm-test\nlocal-hostname: controlnode-rpm-test\n' > meta-data
cloud-localds seed.img user-data meta-data
# Use an available local port and an isolated NAT NIC. KVM is optional on hosted runners.
port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
accel=tcg
cpu=max
if [[ -r /dev/kvm && -w /dev/kvm ]]; then accel=kvm; cpu=host; fi
"$qemu" -machine "$machine" -accel "$accel" -cpu "$cpu" -m 4096 -smp 2 \
    -display none -monitor none -serial "file:$work/serial.log" \
    -drive "if=pflash,format=raw,unit=0,file=$code,readonly=on" \
    -drive "if=pflash,format=raw,unit=1,file=$work/vars.fd" \
    -drive "file=$work/$image,if=virtio,format=qcow2" \
    -drive "file=$work/seed.img,if=virtio,format=raw,readonly=on" \
    -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:$port-:22" \
    -device virtio-net-pci,netdev=net0 -daemonize -pidfile "$work/qemu.pid"
ssh_opts=(-i "$work/ssh-key" -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o "UserKnownHostsFile=$work/known_hosts" -o ConnectTimeout=5 -o ServerAliveInterval=15 -o ServerAliveCountMax=4)
guest=almalinux@127.0.0.1
ready=0
for ((i=0;i<120;i++)); do
    if ssh "${ssh_opts[@]}" -p "$port" "$guest" true 2>/dev/null; then ready=1; break; fi
    kill -0 "$(cat "$work/qemu.pid")"
    sleep 5
done
(( ready == 1 ))
ssh "${ssh_opts[@]}" -p "$port" "$guest" 'sudo timeout 300 cloud-init status --wait'
mapfile -t rpms < <(find "$out/RPMS" -type f -name '*.rpm' | sort)
(( ${#rpms[@]} > 0 ))
ssh "${ssh_opts[@]}" -p "$port" "$guest" 'mkdir -p ~/rpm-test'
scp "${ssh_opts[@]}" -P "$port" "${rpms[@]}" "$guest:rpm-test/"
# Pass only the guest test script, package version and RPMs (not repository credentials).
ssh "${ssh_opts[@]}" -p "$port" "$guest" \
    "sudo bash -s -- '$VERSION' '$RELEASE' '$ARCH'" < "$recipe_dir/test-guest.sh"
