#!/usr/bin/env python3
"""Generate signed RPM metadata with absolute GitHub Release asset URLs."""
import argparse
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit
from repo import CHANNELS, EL_VERSIONS, RUNNERS, check_key, check_rpm, digest, rpmdb, run, sign_blob, verify_blob

COMMON = "http://linux.duke.edu/metadata/common"
RPM = "http://linux.duke.edu/metadata/rpm"
REPOMD = "http://linux.duke.edu/metadata/repo"
LIMIT = 900 * 1024**2


def sha(data):
    return hashlib.sha256(data).hexdigest()


def xml(root, namespace):
    ET.register_namespace("", namespace)
    ET.register_namespace("rpm", RPM)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def rewrite_primary(repodata, locations):
    repomd = repodata / "repomd.xml"
    root = ET.parse(repomd).getroot()
    ns = {"r": REPOMD}
    item = root.find("r:data[@type='primary']", ns)
    location = item.find("r:location", ns)
    old = repodata.parent / location.attrib["href"]
    primary = ET.fromstring(gzip.decompress(old.read_bytes()))
    seen = set()
    for package in primary.findall(f"{{{COMMON}}}package"):
        loc = package.find(f"{{{COMMON}}}location")
        href = loc.attrib["href"]
        if href not in locations or href in seen:
            raise ValueError(f"Unexpected package metadata location: {href}")
        base, filename = locations[href].rsplit("/", 1)
        loc.attrib["{http://www.w3.org/XML/1998/namespace}base"] = base + "/"
        loc.attrib["href"] = filename
        seen.add(href)
    if seen != set(locations):
        raise ValueError("Incomplete primary metadata")
    raw = xml(primary, COMMON)
    compressed = gzip.compress(raw, mtime=0)
    new = repodata / (sha(compressed) + "-primary.xml.gz")
    new.write_bytes(compressed)
    if old != new:
        old.unlink()
    location.attrib["href"] = "repodata/" + new.name
    for field, value in (("checksum", sha(compressed)), ("open-checksum", sha(raw)),
                         ("size", len(compressed)), ("open-size", len(raw))):
        node = item.find("r:" + field, ns)
        node.text = str(value)
        if "checksum" in field:
            node.attrib["type"] = "sha256"
    repomd.write_bytes(xml(root, REPOMD))


def create_view(site, channel, el, arch, packages, key):
    dest = site / channel / "el" / el / arch
    dest.mkdir(parents=True)
    locations = {}
    nevras = set()
    with tempfile.TemporaryDirectory() as t:
        pool = Path(t)
        for p in packages:
            for a in p["assets"]:
                if a["kind"] != "rpm":
                    continue
                file = Path(a["path"])
                nevra = subprocess.check_output(["rpm", "-qp", "--qf", "%{NAME}-%{EPOCH}:%{VERSION}-%{RELEASE}.%{ARCH}", str(file)], text=True)
                if nevra in nevras:
                    raise ValueError(f"Duplicate package NEVRA: {nevra}")
                nevras.add(nevra)
                name = digest(file) + ".rpm"
                try:
                    os.link(file, pool / name)
                except OSError:
                    shutil.copyfile(file, pool / name)
                locations[name] = a["url"]
        run("createrepo_c", "--no-database", "--checksum", "sha256",
            "--general-compress-type", "gz", "--outputdir", str(dest), str(pool))
    rewrite_primary(dest / "repodata", locations)
    run("gpg", "--batch", "--yes", "--armor", "--local-user", key, "--detach-sign",
        str(dest / "repodata/repomd.xml"))
    return len(locations)


def build(catalog, output, key):
    if catalog["schema"] != 1:
        raise ValueError("Unknown catalog schema")
    base = catalog["base_url"].rstrip("/")
    repo = catalog["repository"]
    if urlsplit(base).scheme != "https" or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Invalid repository URL")
    check_key(key)
    output = Path(output).resolve()
    if output.exists():
        raise ValueError("Output directory must not exist")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as t:
        tmp = Path(t)
        site = tmp / "site"
        site.mkdir()
        databases = {}
        packages = catalog["packages"]
        if not packages:
            raise ValueError("No signed published packages")
        verified = set()
        active_keys = sorted({key} | {p["signing_key"] for p in packages})
        for fingerprint in active_keys:
            check_key(fingerprint)
            key_dir = tmp / fingerprint
            key_dir.mkdir()
            databases[fingerprint] = rpmdb(fingerprint, key_dir)
        keyring = site / "RPM-GPG-KEY-ControlNode"
        keyring.write_bytes(run("gpg", "--batch", "--armor", "--export", *active_keys, stdout=subprocess.PIPE).stdout)
        sign_blob(keyring)
        verify_blob(keyring)
        for p in packages:
            el, arch = str(p["el"]), p["arch"]
            if el not in EL_VERSIONS or arch not in RUNNERS or not set(p["channels"]) <= set(CHANNELS):
                raise ValueError("Invalid platform or channel")
            for a in p["assets"]:
                file = Path(a["path"])
                url = a["url"]
                if not url.startswith(f"https://github.com/{repo}/releases/download/") or url.rsplit("/", 1)[1] != a["filename"]:
                    raise ValueError("Invalid release URL")
                if digest(file) != a["sha256"]:
                    raise ValueError(f"Package checksum mismatch: {file}")
                if (file, el, arch, p["signing_key"]) not in verified:
                    rpm_arch = check_rpm(file, databases[p["signing_key"]], el, arch)
                    if a["kind"] != ("srpm" if rpm_arch in ("src", "nosrc") else "rpm"):
                        raise ValueError("Incorrect RPM kind")
                    verified.add((file, el, arch, p["signing_key"]))
        rows = []
        for channel in CHANNELS:
            for el in EL_VERSIONS:
                for arch in RUNNERS:
                    view = [p for p in packages if channel in p["channels"] and str(p["el"]) == el and p["arch"] == arch]
                    count = create_view(site, channel, el, arch, view, key)
                    rows.append(f'<tr><td>{channel.upper()}</td><td>EL{el}</td><td>{arch}</td><td>{count}</td><td><a href="controlnode-{channel}-el{el}.repo">.repo</a></td></tr>')
                (site / f"controlnode-{channel}-el{el}.repo").write_text(
                    f"[controlnode-{channel}]\nname=ControlNo.de Repo - {channel.upper()} (EL{el})\n"
                    f"baseurl={base}/{channel}/el/{el}/$basearch/\nenabled=1\n"
                    f"gpgcheck=1\nrepo_gpgcheck=1\ngpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-ControlNode\n"
                    "sslverify=1\nmetadata_expire=3600\nskip_if_unavailable=False\n")
        links = "".join(f'<li>{html.escape(p["name"])} {html.escape(p["version"])}-{p["release"]} / EL{p["el"]} / {p["arch"]}: '
                        + " · ".join(f'<a href="{html.escape(a["url"], quote=True)}">{html.escape(a["filename"].split("--", 1)[-1])}</a>' for a in p["assets"])
                        + "</li>" for p in packages)
        site.joinpath("index.html").write_text(f'''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>ControlNo.de Repo</title><style>
body{{font:16px/1.6 system-ui,sans-serif;max-width:960px;margin:3rem auto;padding:0 1.25rem;color:#172132}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:.6rem;border-bottom:1px solid #ddd}}
code{{overflow-wrap:anywhere}}a{{color:#1357a6}}li{{margin-bottom:.7rem;overflow-wrap:anywhere}}
</style><h1>ControlNo.de Repo</h1><p>RPM packages for Enterprise Linux 10.</p>
<p>Choose one channel and the correct EL version. Enable EPEL and CRB for dependencies.
LTS follows the configured supported series; Latest follows stable upstream releases; Testing may contain newer packaging revisions.</p>
<p>First verify and install the current public keyring with the <a href="https://github.com/ControlNodeService/Repo/blob/main/scripts/refresh-keyring.sh">keyring refresh script</a>. Then copy the chosen .repo file to /etc/yum.repos.d/ and use DNF. Refresh the verified public keys before updates.</p>
<p>Metadata signing fingerprint: <code>{key}</code> · <a href="RPM-GPG-KEY-ControlNode">Public keyring</a> · <a href="RPM-GPG-KEY-ControlNode.sigstore.json">Sigstore verification bundle</a> · <a href="https://github.com/{repo}">Source repository</a></p>
<table><thead><tr><th>Channel</th><th>Distribution</th><th>Architecture</th><th>RPMs</th><th>Configuration</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<h2>Release assets</h2><ul>{links}</ul></html>''')
        site.joinpath(".nojekyll").touch()
        if list(site.rglob("*.rpm")):
            raise ValueError("Pages must not contain RPMs")
        size = sum(p.stat().st_size for p in site.rglob("*") if p.is_file())
        if size > LIMIT:
            raise ValueError(f"Pages size {size:,} exceeds 900 MiB budget")
        print(f"Pages content: {size:,} bytes ({size / 1024**2:.3f} MiB), {len(CHANNELS) * len(EL_VERSIONS) * len(RUNNERS)} views")
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                f.write(f"### Pages storage\n\n{size:,} bytes ({size/1024**2:.3f} MiB) of 900 MiB configured budget.\n")
        site.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--gpg-key", required=True)
    args = parser.parse_args()
    build(json.loads(Path(args.catalog).read_text()), args.output, args.gpg_key)
