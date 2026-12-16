#!/usr/bin/env bash
# Run on an RPM client, or verify once and distribute the resulting public keyring via Ansible.
# No private key, GitHub login or signing service is needed on the client.
set -euo pipefail
base=${1:-https://controlnodeservice.github.io/Repo}
base=${base%/}
[[ "$base" == https://* ]]
channel=${2:-}
el=${3:-}
if [[ -n "$channel" ]]; then
  [[ "$channel" == lts || "$channel" == latest || "$channel" == testing ]]
  [[ "$el" == 9 || "$el" == 10 ]]
fi
command -v cosign >/dev/null || { echo "Install Cosign v3 from a trusted distribution first." >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl --proto "=https" --proto-redir "=https" -fSL --retry 3 "$base/RPM-GPG-KEY-ControlNode" -o "$work/keyring"
curl --proto "=https" --proto-redir "=https" -fSL --retry 3 "$base/RPM-GPG-KEY-ControlNode.sigstore.json" -o "$work/keyring.sigstore.json"
cosign verify-blob --bundle "$work/keyring.sigstore.json" \
  --certificate-identity "https://github.com/ControlNodeService/Repo/.github/workflows/publish.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" "$work/keyring"
# The repository owner proves the current public keyring with OIDC and Sigstore.
if grep -q "BEGIN PGP PRIVATE KEY BLOCK" "$work/keyring"; then exit 1; fi
if [[ $EUID -eq 0 ]]; then elevate=(); else elevate=(sudo); fi
"${elevate[@]}" install -D -m0644 "$work/keyring" /etc/pki/rpm-gpg/RPM-GPG-KEY-ControlNode
if [[ -n "$channel" ]]; then
  # Construct the configuration locally instead of trusting arbitrary remote repo settings.
  cat > "$work/controlnode.repo" <<EOF
[controlnode-$channel]
name=ControlNo.de Repo - $channel (EL$el)
baseurl=$base/$channel/el/$el/\$basearch/
enabled=1
gpgcheck=1
repo_gpgcheck=1
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-ControlNode
sslverify=1
metadata_expire=3600
skip_if_unavailable=False
EOF
  "${elevate[@]}" install -D -m0644 "$work/controlnode.repo" /etc/yum.repos.d/controlnode.repo
fi
printf "Verified and installed current ControlNo.de public keys.\n"
