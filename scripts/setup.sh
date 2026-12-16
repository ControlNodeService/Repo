#!/usr/bin/env bash
# Run on a trusted administrator workstation with authenticated GitHub CLI.
# Keep the generated private-key backup outside the source repository.
set -euo pipefail
repo=ControlNodeService/Repo
: "${1:?Usage: bash scripts/setup.sh /secure/path/to/private-key-backup.asc}"
backup=$(realpath -m "$1")
umask 077
test ! -e "$backup"
case "$backup" in "$PWD"/*) echo "Choose a backup path outside the checkout"; exit 1;; esac
gh auth status
if gh variable get REPO_SIGNING_FINGERPRINT --repo "$repo" >/dev/null 2>&1; then
  echo "A signing identity already exists. Restore its existing key instead of generating a new one." >&2
  exit 1
fi
home=$(mktemp -d)
trap 'rm -rf "$home"' EXIT
export GNUPGHOME="$home"
gpg --batch --pinentry-mode loopback --passphrase '' --quick-generate-key \
  'ControlNo.de Repo (RPM signing)' rsa3072 sign 0
fingerprint=$(gpg --with-colons --list-secret-keys | awk -F: '$1=="fpr"{print $10;exit}')
gpg --batch --armor --export-secret-keys "$fingerprint" > "$backup"
gpg --armor --export "$fingerprint" > "$backup.public.asc"
gh secret set REPO_SIGNING_KEY --repo "$repo" < "$backup"
gh variable set REPO_SIGNING_FINGERPRINT --repo "$repo" --body "$fingerprint"
# Enable Pages for Actions. Preserve an existing Pages site's domain and settings.
if gh api "repos/$repo/pages" >/dev/null 2>&1; then
  gh api --method PUT "repos/$repo/pages" -f build_type=workflow
else
  gh api --method POST "repos/$repo/pages" -f build_type=workflow
fi
printf 'Signing fingerprint: %s\nPrivate key backup: %s\n' "$fingerprint" "$backup"
gh workflow run publish.yml --repo "$repo" --ref main
