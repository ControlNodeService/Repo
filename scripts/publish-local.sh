#!/usr/bin/env bash
# Run only on a trusted signing workstation with a local GPG key and authenticated gh.
set -euo pipefail
repo=ControlNodeService/Repo
cd "$(dirname "$0")/.."
: "${1:?Usage: bash scripts/publish-local.sh RUN_ID GPG_FINGERPRINT}" "${2:?Pass the local signing key full fingerprint}"
run_id=$1
key=${2^^}
[[ $run_id =~ ^[0-9]+$ && $key =~ ^[A-F0-9]{40}$ ]]
if [[ $EUID -eq 0 ]]; then echo "Use a dedicated unprivileged signing account." >&2; exit 1; fi
if [[ -t 0 ]]; then export GPG_TTY=$(tty); fi
for tool in gh git gpg rpm rpmkeys rpmsign createrepo_c python3; do command -v "$tool" >/dev/null; done
gh auth status
gpg --list-secret-keys "$key" >/dev/null
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
umask 077
gh run view "$run_id" --repo "$repo" --json headBranch,headSha,status,conclusion,workflowName > "$work/run.json"
GITHUB_SHA=$(python3 - "$work/run.json" <<'PY'
import json, re, sys
r=json.load(open(sys.argv[1]))
if (r["headBranch"], r["status"], r["conclusion"], r["workflowName"]) != ("main","completed","success","Build RPM packages"):
    raise SystemExit("Expected a successful build workflow from main")
if not re.fullmatch(r"[0-9a-f]{40}", r["headSha"]):
    raise SystemExit("Invalid build commit")
print(r["headSha"])
PY
)
export GITHUB_SHA
# Check that the build originated in the repository default-branch history.
git fetch --no-tags origin main
git merge-base --is-ancestor "$GITHUB_SHA" FETCH_HEAD
gh run download "$run_id" --repo "$repo" --name frozen-plan --dir "$work"
python3 - "$work/plan.json" <<'PY'
import json,sys
p=json.load(open(sys.argv[1]))
if p["repository"]!="ControlNodeService/Repo" or p["schema"]!=1:
    raise SystemExit("Unexpected build plan")
PY
mkdir -p "$work/artifacts"
if python3 -c 'import json,sys; sys.exit(not bool(json.load(open(sys.argv[1]))["include"]))' "$work/plan.json"; then
  gh run download "$run_id" --repo "$repo" --pattern "rpm-*" --dir "$work/artifacts"
fi
# Keep the signing key in the local GnuPG keyring. The agent can prompt locally.
python3 scripts/repo.py publish --plan "$work/plan.json" --artifacts "$work/artifacts" --gpg-key "$key"
# Use the configured Pages base URL, if a custom domain has been configured.
base_url=https://controlnodeservice.github.io/Repo
cname=""
if gh api "repos/$repo/pages" > "$work/pages.json" 2>/dev/null; then
  base_url=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["html_url"])' "$work/pages.json")
  cname=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("cname") or "")' "$work/pages.json")
fi
python3 scripts/repo.py catalog --plan "$work/plan.json" --download-dir "$work/downloads" --output "$work/catalog.json" --base-url "$base_url" --gpg-key "$key"
python3 scripts/pages.py --catalog "$work/catalog.json" --output "$work/site" --gpg-key "$key"
if [[ -n $cname ]]; then printf "%s\n" "$cname" > "$work/site/CNAME"; fi
# Publish only the generated static files. No private key or local credentials enter Git.
git init -q -b gh-pages "$work/pages"
git -C "$work/pages" config credential.helper ""
git -C "$work/pages" config --add credential.helper "!gh auth git-credential"
git -C "$work/pages" remote add origin "https://github.com/$repo.git"
branch=$(git -C "$work/pages" ls-remote --heads origin refs/heads/gh-pages)
if [[ -n $branch ]]; then
  git -C "$work/pages" fetch --depth=1 origin refs/heads/gh-pages
  git -C "$work/pages" checkout -q -B gh-pages FETCH_HEAD
  git -C "$work/pages" rm -r --ignore-unmatch -- .
fi
cp -a "$work/site/." "$work/pages/"
# Fail closed if the metadata generator produced a private key or RPM payload.
if find "$work/pages" -path "$work/pages/.git" -prune -o -type f -name "*.rpm" -print | grep .; then
  echo "Unexpected RPM in Pages" >&2; exit 1
fi
if grep -rIl --exclude-dir=.git -- "BEGIN PGP PRIVATE KEY BLOCK" "$work/pages" | grep .; then
  echo "Unexpected private key in Pages" >&2; exit 1
fi
git -C "$work/pages" add -A
if ! git -C "$work/pages" diff --cached --quiet; then
  git -C "$work/pages" commit -m "Publish signed repository metadata for build $run_id"
  git -C "$work/pages" push origin HEAD:refs/heads/gh-pages
fi
# Enable branch-based GitHub Pages using the local administrator session.
if gh api "repos/$repo/pages" >/dev/null 2>&1; then
  gh api --method PUT "repos/$repo/pages" -f build_type=legacy -f "source[branch]=gh-pages" -f "source[path]=/"
else
  gh api --method POST "repos/$repo/pages" -f build_type=legacy -f "source[branch]=gh-pages" -f "source[path]=/"
fi
printf "Published signed RPMs and metadata: %s\n" "$base_url"
