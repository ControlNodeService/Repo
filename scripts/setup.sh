#!/usr/bin/env bash
# Create a dedicated signing identity in the local GnuPG keyring.
# No private key is exported or sent to GitHub.
set -euo pipefail
if [[ $# -ne 0 ]]; then echo "Usage: bash scripts/setup.sh" >&2; exit 1; fi
if [[ $EUID -eq 0 ]]; then echo "Use a dedicated unprivileged signing account." >&2; exit 1; fi
if [[ -t 0 ]]; then export GPG_TTY=$(tty); fi
gpg --quick-generate-key "ControlNo.de Repo (RPM signing)" rsa3072 sign 2y
gpg --list-secret-keys --with-fingerprint "ControlNo.de Repo (RPM signing)"
printf "\nKeep the private key and its protected offline backup on your own equipment.\n"
printf "Use its full fingerprint with scripts/publish-local.sh. Only public keys and signed files are published.\n"
