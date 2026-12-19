#!/usr/bin/env python3
"""Plan builds and publish RPMs with ephemeral OpenPGP signatures and keyless attestations."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
CHANNELS = ("lts", "latest", "testing")
EL_VERSIONS = ("10",)
RUNNERS = {"x86_64": "ubuntu-24.04", "aarch64": "ubuntu-24.04-arm"}
SIGNER = "https://github.com/ControlNodeService/Repo/.github/workflows/publish.yml@refs/heads/main"
ISSUER = "https://token.actions.githubusercontent.com"



def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def gh(*args):
    return run("gh", *args, text=True, stdout=subprocess.PIPE).stdout


def api_list(endpoint):
    pages = json.loads(gh("api", "--paginate", "--slurp", endpoint + "?per_page=100"))
    return [item for page in pages for item in page]


def version_key(version):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError(f"Invalid version: {version}")
    return tuple(map(int, version.split(".")))


def choose_versions(recipe, upstream):
    versions = []
    for r in upstream:
        tag = r["tag_name"]
        if not r["draft"] and not r["prerelease"] and re.fullmatch(r"v?[0-9]+\.[0-9]+(?:\.[0-9]+)?", tag):
            parts = tag.removeprefix("v").split(".")
            versions.append(".".join(parts + ["0"] * (3 - len(parts))))
    latest = max(versions, key=version_key)
    lts = max((v for v in versions if v.rsplit(".", 1)[0] == recipe["lts_series"]), key=version_key)
    test = recipe.get("testing") or {}
    candidate = test.get("version", latest)
    version_key(candidate)
    release = int(recipe["release"])
    return {
        "lts": (lts, release),
        "latest": (latest, release),
        "testing": (candidate, int(test.get("release", release))),
    }


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def plan(args):
    existing = {r["tag_name"]: r for r in api_list(f"repos/{args.repository}/releases")}
    selected = {}
    for file in sorted((ROOT / "packages").glob("*/package.json")):
        recipe = json.loads(file.read_text())
        name = recipe["name"]
        if name != file.parent.name or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
            raise ValueError("Invalid recipe name")
        for channel, (version, release) in choose_versions(recipe, api_list(f"repos/{recipe['upstream']}/releases")).items():
            if release < 1:
                raise ValueError("Invalid packaging revision")
            for el in recipe["platforms"]["el"]:
                tag = f"{name}-v{version}-r{release}-el{el}"
                if tag not in selected:
                    platforms = [{"el": el, "arch": arch} for arch in recipe["platforms"]["arch"]]
                    if not platforms or any(p["el"] not in EL_VERSIONS or p["arch"] not in RUNNERS for p in platforms):
                        raise ValueError("Invalid recipe platform")
                    selected[tag] = dict(package=name, version=version, release=release, tag=tag,
                                         platforms=platforms, channels=[])
                selected[tag]["channels"].append(channel)
    if not selected:
        raise ValueError("No package recipes")
    builds = []
    for target in selected.values():
        current = existing.get(target["tag"])
        if current and not current["draft"]:
            assets = {a["name"] for a in current["assets"]}
            if not {"manifest.json", "manifest.json.sigstore.json", "RPM-GPG-KEY-ControlNode.asc"} <= assets:
                raise ValueError(f"Incomplete published release: {target['tag']}; bump packaging revision")
            continue
        for p in target["platforms"]:
            builds.append(dict(package=target["package"], version=target["version"],
                               release=target["release"], tag=target["tag"],
                               runner=RUNNERS[p["arch"]], **p))
    result = dict(schema=1, repository=args.repository, releases=list(selected.values()), include=builds)
    write_json(args.output, result)
    if args.github_output:
        with open(args.github_output, "a") as f:
            print("matrix=" + json.dumps({"include": builds}, separators=(",", ":")), file=f)
            print("has_builds=" + str(bool(builds)).lower(), file=f)
    print(f"Selected {len(selected)} release(s); {len(builds)} build(s)")


def check_key(key):
    if not re.fullmatch(r"[A-Fa-f0-9]{40}", key):
        raise ValueError("Expected full OpenPGP fingerprint")
    out = run("gpg", "--batch", "--with-colons", "--list-keys", key,
              text=True, stdout=subprocess.PIPE).stdout
    fingerprints = [line.split(":")[9] for line in out.splitlines() if line.startswith("fpr:")]
    if key.upper() != fingerprints[0]:
        raise ValueError("Unexpected signing key")


def sign_blob(path):
    run("cosign", "sign-blob", "--yes", "--bundle", str(path) + ".sigstore.json", str(path))


def verify_blob(path):
    run("cosign", "verify-blob", "--bundle", str(path) + ".sigstore.json",
        "--certificate-identity", SIGNER, "--certificate-oidc-issuer", ISSUER, str(path))


def import_release_key(public, manifest):
    if digest(public) != manifest["public_key_sha256"]:
        raise ValueError("Release public key hash mismatch")
    result = run("gpg", "--batch", "--with-colons", "--import-options", "show-only",
                 "--dry-run", "--import", str(public), text=True, stdout=subprocess.PIPE).stdout
    records = [row.split(":") for row in result.splitlines()]
    primary = [records[i+1][9] for i, row in enumerate(records)
               if row[0] == "pub" and i+1 < len(records) and records[i+1][0] == "fpr"]
    if primary != [manifest["signing_key"]]:
        raise ValueError("Unexpected release signing identity")
    run("gpg", "--batch", "--import", str(public))
    check_key(primary[0])
    return primary[0]


def check_rpm(path, db, el, arch):
    hdr = run("rpm", "-qp", "--qf", "%{ARCH} %{RELEASE} %{SOURCEPACKAGE}", str(path),
              text=True, stdout=subprocess.PIPE).stdout.split()
    if len(hdr) != 3 or hdr[0] not in (arch, "noarch", "src", "nosrc") or not hdr[1].endswith(".el" + el):
        raise ValueError(f"Incorrect target RPM: {path}")
    result = run("rpmkeys", "--dbpath", str(db), "-Kv", str(path), text=True, stdout=subprocess.PIPE)
    if not re.search(r"Signature[^\n]*: OK", result.stdout, re.IGNORECASE):
        raise ValueError(f"Missing valid RPM signature: {path}")
    return "src" if hdr[2] == "1" else hdr[0]


def rpmdb(key, directory):
    db = Path(directory) / "rpmdb"
    db.mkdir()
    public = Path(directory) / "public.asc"
    public.write_bytes(run("gpg", "--batch", "--armor", "--export", key, stdout=subprocess.PIPE).stdout)
    run("rpm", "--dbpath", str(db), "--import", str(public))
    return db


def publish(args):
    frozen = json.loads(Path(args.plan).read_text())
    repo = frozen["repository"]
    existing = {r["tag_name"]: r for r in api_list(f"repos/{repo}/releases")}
    check_key(args.gpg_key)
    infos = [p for p in Path(args.artifacts).rglob("build-info.json")]
    for target in frozen["releases"]:
        tag = target["tag"]
        current = existing.get(tag)
        if current and not current["draft"]:
            continue
        # Publish each complete EL group independently. A failed platform never becomes a partial release.
        selections = []
        for platform in target["platforms"]:
            expected = {k: target[k] for k in ("package", "version", "release")} | platform
            matches = [p.parent for p in infos if all(json.loads(p.read_text()).get(k) == v for k, v in expected.items())]
            if len(matches) > 1:
                raise ValueError(f"Duplicate build artifacts: {expected}")
            if not matches:
                break
            selections.append(matches[0])
        if len(selections) != len(target["platforms"]):
            print(f"Skipping incomplete EL release {tag}; previous published version remains available")
            continue
        with tempfile.TemporaryDirectory() as temp:
            tmp = Path(temp)
            db = rpmdb(args.gpg_key, tmp)
            assets = []
            for platform, root in zip(target["platforms"], selections):
                expected = {k: target[k] for k in ("package", "version", "release")} | platform
                paths = sorted(root.rglob("*.rpm"))
                if not any(p.name.endswith(".src.rpm") for p in paths) or not any(not p.name.endswith(".src.rpm") for p in paths):
                    raise ValueError(f"Missing binary or source RPMs: {expected}")
                for p in paths:
                    name = f"el{platform['el']}-{platform['arch']}--{p.name}"
                    file = tmp / name
                    if file.exists():
                        raise ValueError(f"Duplicate asset {name}")
                    shutil.copyfile(p, file)
                    run("rpmsign", "--define", f"_gpg_name {args.gpg_key}",
                        "--define", "__gpg /usr/bin/gpg", "--define", "_gpg_digest_algo sha256",
                        "--addsign", str(file))
                    arch = check_rpm(file, db, platform["el"], platform["arch"])
                    assets.append(dict(filename=name, sha256=digest(file), size=file.stat().st_size,
                                       kind="srpm" if arch in ("src", "nosrc") else "rpm", **platform))
            public = tmp / "RPM-GPG-KEY-ControlNode.asc"
            public.write_bytes(run("gpg", "--batch", "--armor", "--export", args.gpg_key, stdout=subprocess.PIPE).stdout)
            manifest = tmp / "manifest.json"
            write_json(manifest, dict(schema=1, **{k: target[k] for k in ("package", "version", "release", "tag", "platforms")}, assets=assets,
                                      source_commit=os.environ.get("GITHUB_SHA", ""), signing_key=args.gpg_key, public_key_sha256=digest(public)))
            sign_blob(manifest)
            verify_blob(manifest)
            sums = tmp / "SHA256SUMS"
            sums.write_text("".join(f"{a['sha256']}  {a['filename']}\n" for a in assets))
            payload = [str(tmp / a["filename"]) for a in assets] + [str(manifest), str(manifest) + ".sigstore.json", str(public), str(sums)]
            if len(payload) > 1000 or any(Path(p).stat().st_size >= 2 * 1024**3 for p in payload):
                raise ValueError("GitHub release asset limit exceeded")
            if not current:
                gh("release", "create", tag, "--repo", repo, "--draft", "--latest=false",
                   "--target", os.environ["GITHUB_SHA"], "--title", tag,
                   "--notes", "OpenPGP-signed RPMs with a Sigstore-signed manifest and public key. No private key is retained.")
            else:
                expected_names = {Path(p).name for p in payload}
                # Do not silently retain assets from an incompatible failed build.
                if set(a["name"] for a in current["assets"]) - expected_names:
                    raise ValueError(f"Unexpected draft assets: {tag}")
            # Overwrite only unpublished draft assets left by a failed upload.
            gh("release", "upload", tag, *payload, "--clobber", "--repo", repo)
            gh("release", "edit", tag, "--draft=false", "--latest=false", "--repo", repo)
            print(f"Published {tag}")


def available_releases(targets, published):
    """Use the newest complete available release for each desired EL/channel."""
    selected = {}
    for target in targets:
        el = target["platforms"][0]["el"]
        prefix = re.escape(target["package"])
        pattern = re.compile(rf"{prefix}-v([0-9]+\.[0-9]+\.[0-9]+)-r([1-9][0-9]*)-el{el}")
        desired = (version_key(target["version"]), target["release"])
        candidates = []
        for tag in published:
            match = pattern.fullmatch(tag)
            if match:
                v, rev = match.groups()
                rank = (version_key(v), int(rev))
                if rank <= desired:
                    candidates.append((rank, v, int(rev), tag))
        for channel in target["channels"]:
            eligible = [c for c in candidates if channel != "lts" or c[0][0][:2] == desired[0][:2]]
            if not eligible:
                print(f"No complete release yet for {target['package']} EL{el} {channel}", file=sys.stderr)
                continue
            _, version, release, tag = max(eligible)
            if tag not in selected:
                selected[tag] = target | dict(version=version, release=release, tag=tag, channels=[])
            if channel not in selected[tag]["channels"]:
                selected[tag]["channels"].append(channel)
    return list(selected.values())


def catalog(args):
    frozen = json.loads(Path(args.plan).read_text())
    repo = frozen["repository"]
    check_key(args.gpg_key)
    output = Path(args.download_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    packages = []
    published = {r["tag_name"] for r in api_list(f"repos/{repo}/releases") if not r["draft"]}
    for target in available_releases(frozen["releases"], published):
        tag = target["tag"]
        folder = output / tag
        folder.mkdir(exist_ok=True)
        r = json.loads(gh("release", "view", tag, "--repo", repo, "--json", "isDraft,tagName,assets"))
        if r["isDraft"] or r["tagName"] != tag:
            raise ValueError(f"Release is not published: {tag}")
        gh("release", "download", tag, "--repo", repo, "--pattern", "manifest.json*",
           "--dir", str(folder), "--clobber")
        verify_blob(folder / "manifest.json")
        manifest = json.loads((folder / "manifest.json").read_text())
        if manifest["schema"] != 1 or any(manifest[k] != target[k] for k in ("package", "version", "release", "tag", "platforms")):
            raise ValueError(f"Release manifest mismatch: {tag}")
        gh("release", "download", tag, "--repo", repo, "--pattern", "RPM-GPG-KEY-ControlNode.asc",
           "--dir", str(folder), "--clobber")
        signing_key = import_release_key(folder / "RPM-GPG-KEY-ControlNode.asc", manifest)
        names = set()
        for a in manifest["assets"]:
            name = a["filename"]
            if name in names or not re.fullmatch(r"[A-Za-z0-9_.+-]+\.rpm", name):
                raise ValueError("Unsafe or duplicate asset name")
            names.add(name)
        if not names.issubset({a["name"] for a in r["assets"]}):
            raise ValueError("Missing release assets")
        # Source RPMs are linked on the website; only binary RPMs are needed for metadata.
        gh("release", "download", tag, "--repo", repo, "--pattern", "*.rpm", "--dir", str(folder), "--clobber")
        for platform in target["platforms"]:
            assets = []
            for a in manifest["assets"]:
                if any(a[k] != v for k, v in platform.items()):
                    continue
                file = folder / a["filename"]
                if digest(file) != a["sha256"] or file.stat().st_size != a["size"]:
                    raise ValueError(f"Release asset checksum mismatch: {file}")
                assets.append(a | dict(path=str(file), url=f"https://github.com/{repo}/releases/download/{quote(tag)}/{quote(file.name)}"))
            if not any(a["kind"] == "rpm" for a in assets):
                raise ValueError("Missing platform binaries")
            packages.append(dict(name=target["package"], version=target["version"], release=target["release"],
                                 channels=target["channels"], signing_key=signing_key, **platform, assets=assets))
    write_json(args.output, dict(schema=1, repository=repo, base_url=args.base_url.rstrip("/"), packages=packages))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("plan")
    p.add_argument("--repository", required=True)
    p.add_argument("--output", default="plan.json")
    p.add_argument("--github-output")
    p.set_defaults(func=plan)
    p = commands.add_parser("publish")
    p.add_argument("--plan", required=True)
    p.add_argument("--artifacts", required=True)
    p.add_argument("--gpg-key", required=True)
    p.set_defaults(func=publish)
    p = commands.add_parser("catalog")
    p.add_argument("--plan", required=True)
    p.add_argument("--download-dir", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--base-url", required=True)
    p.add_argument("--gpg-key", required=True)
    p.set_defaults(func=catalog)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
