#!/usr/bin/env bash
# Runs as root only inside the disposable AlmaLinux guest.
set -euo pipefail
version=$1
release=$2
arch=$3
diagnostics() {
    local status=$?
    if (( status != 0 )); then
        journalctl -u incus -u lxcfs --no-pager -n 150 || true
        incus list || true
        incus info controlnode-smoke --show-log || true
    fi
    exit "$status"
}
trap diagnostics EXIT
. /etc/os-release
[[ $ID == almalinux && $VERSION_ID == 10* && $(uname -m) == "$arch" ]]
uname -r
dnf -y install epel-release dnf-plugins-core
dnf config-manager --set-enabled crb
dnf -y install /home/almalinux/rpm-test/*.rpm
# Verify installed RPM identity rather than merely any executable on PATH.
[[ $(rpm -q --qf '%{VERSION}-%{RELEASE}.%{ARCH}' incus) == "$version-$release.el10.$arch" ]]
incus --version
incusd --version
incus-agent --version
[[ $(getenforce) == Enforcing ]]
# Standard upstream host setup on this fresh VM. Never disable SELinux or use
# a privileged test container to make a broken package appear functional.
for f in /etc/subuid /etc/subgid; do
    touch "$f"
    if ! awk -F: '$1=="root" && $3>=10000000 {found=1} END {exit !found}' "$f"; then
        # This range is reserved for the disposable test host.
        printf 'root:100000000:100000000\n' >> "$f"
    fi
done
systemctl enable --now incus
timeout 120 incusd waitready --timeout=110
incus admin init --preseed <<'EOF'
config: {}
networks:
- name: incusbr0
  type: bridge
  config:
    ipv4.address: 10.231.99.1/24
    ipv4.nat: "true"
    ipv6.address: none
storage_pools:
- name: default
  driver: dir
profiles:
- name: default
  config: {}
  devices:
    root:
      type: disk
      path: /
      pool: default
    eth0:
      type: nic
      network: incusbr0
cluster: null
EOF
timeout 600 incus launch images:almalinux/10 controlnode-smoke -c security.privileged=false
# Wait for the container init, DHCP and DNS.
ready=0
for ((i=0;i<60;i++)); do
    if incus exec controlnode-smoke -- getent hosts linuxcontainers.org >/dev/null 2>&1; then ready=1; break; fi
    sleep 5
done
(( ready == 1 ))
incus exec controlnode-smoke -- sh -ec 'test "$(id -u)" = 0; echo controlnode-test >/root/rpm-test'
incus exec controlnode-smoke -- cat /proc/self/uid_map | awk 'NR==1 {if ($1 != 0 || $2 == 0) exit 1; found=1} END {if (!found) exit 1}'
incus exec controlnode-smoke -- ping -c 1 -W 5 10.231.99.1
# Check persistent storage, restart, and ordinary lifecycle operations.
incus restart controlnode-smoke --timeout 60
[[ $(incus exec controlnode-smoke -- cat /root/rpm-test) == controlnode-test ]]
incus stop controlnode-smoke --timeout 60
incus delete controlnode-smoke
systemctl restart incus
incusd waitready --timeout=120
systemctl is-active incus
echo "EL10 Incus runtime test passed: native package, enforcing SELinux, unprivileged container, DNS, bridge, persistent storage, restart and deletion."
