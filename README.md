# ControlNo.de Repo

Public RPM packaging for Enterprise Linux 9 and 10, initially for Incus.
Binary and source RPMs are stored in GitHub Releases. GitHub Pages contains
only signed repository metadata, public keys, configuration files, and an
installation page. GitHub Actions builds packages without access to any private
signing key. Signing and publication run on a trusted administrator-controlled
workstation.

**Status:** initial packaging and build automation. Check the
[Actions](https://github.com/ControlNodeService/Repo/actions) and
[Releases](https://github.com/ControlNodeService/Repo/releases)
before enabling the repository on a production host.

## Channels and platforms

| Channel | Selection |
| --- | --- |
| LTS | Newest stable patch of the series set in each package recipe |
| Latest | Newest stable upstream release |
| Testing | Optional per-package version and packaging revision; defaults to Latest |

Each channel supports the metadata layouts for EL9/EL10 and
x86_64/aarch64 (12 views). Identical versions shared by multiple channels
are built once per platform and use the same signed Release assets.

Incus currently tracks the upstream 7.0 LTS series. **Check the host
requirements:** Incus 7 requires Linux 6.12 or later and LXC 6.0 or later.
A stock EL9 kernel is not within that upstream kernel requirement; the EL9
RPM build target does not imply stock EL9 runtime support. EL9 needs a
compatible kernel and LXC/dependency versions. Builds fail if dependencies
cannot be resolved. On EL10, verify the actual host configuration,
SELinux policy, storage and networking before production use. The
container smoke test checks installability and executables, not
nested container or VM operation.

## Installation (after first successful publication)

The default site is https://controlnodeservice.github.io/Repo/.
For example, to install from LTS on AlmaLinux 10:

```sh
sudo dnf install -y epel-release dnf-plugins-core
sudo dnf config-manager --set-enabled crb
sudo curl -fsSL https://controlnodeservice.github.io/Repo/controlnode-lts-el10.repo \
  -o /etc/yum.repos.d/controlnode.repo
sudo dnf install incus
sudo systemctl enable --now incus
sudo incus admin init
```

The installation page lists the signing fingerprint and the six .repo files
(channel × EL release; DNF expands `$basearch`). Compare the fingerprint
with the administrator's trusted copy before accepting a new signing key.
Choose one channel per host. EL9 uses the el9 file.

The RPM includes Incus daemon/client/guest agent/migration tools and private
shared raft and cowsql libraries. The upstream source and its signature
are included in the SRPM. Additional storage/network/VM tools are optional
and should match the intended deployment. Incus administrators have
root-equivalent privileges; grant incus-admin membership only when needed.

## Initial administrator setup

The signing key stays on your own workstation or trusted signing server.
**Never upload a private signing key to GitHub, including Actions Secrets.**
The GitHub repository stores recipes, public keys and signed distributable files.

On a trusted unprivileged AlmaLinux workstation or equivalent, install
`gh`, `git`, `gnupg2`, `rpm`, `rpm-sign`, `createrepo_c`, and `python3`.
Authenticate the GitHub CLI locally with permission to publish releases,
push the metadata branch and configure Pages. Set your local Git commit identity.
Create a separate local RPM GPG signing identity if you do not already have one:

```sh
bash scripts/setup.sh
```

Keep that key in your own GnuPG keyring and retain a protected offline backup.
Once the [build workflow](https://github.com/ControlNodeService/Repo/actions)
succeeds, publish its artifacts with:

```sh
bash scripts/publish-local.sh RUN_ID FULL_GPG_FINGERPRINT
```

The publisher downloads the exact successful main-branch workflow's artifacts,
signs RPMs and metadata using the local GnuPG agent, publishes Releases,
and pushes the signed static site to the dedicated `gh-pages` branch.
It configures GitHub Pages to serve that branch. No private signing
material is transferred to GitHub. It can also be run by a scheduled job on
a trusted signing host with appropriate local authentication; unattended signing
requires a local signing agent or hardware-backed signer configured by the operator.

For `repo.controlno.de`, set the Pages custom domain and create the DNS
CNAME pointing at `controlnodeservice.github.io`. Enable HTTPS when
available. The local publisher reads the configured Pages base URL automatically.

## Packaging additional software

Add a directory under `packages/<name>/`, containing a `package.json`,
build script and RPM spec. The build script runs in a native AlmaLinux
container appropriate for the requested architecture and EL release.

```json
{
  "name": "example",
  "upstream": "owner/project",
  "lts_series": "2.4",
  "release": 1,
  "testing": null,
  "platforms": {"el": ["9", "10"], "arch": ["x86_64", "aarch64"]},
  "build_script": "packages/example/build.sh"
}
```

The planner currently understands stable GitHub Release tags containing
two or three numeric version components (optional v prefix). Each recipe
verifies upstream sources and implements its own build and smoke tests.
It receives PACKAGE, VERSION (three-part), RELEASE, EL_VERSION and ARCH.
Write binary RPMs beneath `/output/RPMS`, source RPMs beneath
`/output/SRPMS`, and a JSON `/output/build-info.json` with package,
version, release (integer), el (string) and arch.

Set `testing` to an object such as
`{"version":"7.7.0","release":2}` to test a packaging revision independently.
The current Incus recipe expects signed stable source archives; prerelease
archives need explicit recipe adaptation. Bump the recipe release integer
for changes to a previously published version. Do not replace a published
RPM with different content under the same version and release.

## Release pipeline

The daily build schedule runs at 03:27 UTC. A push to the package recipes or
scripts also triggers builds.

1. Resolve stable/LTS/testing versions and freeze a build plan.
2. Build missing releases on native x86_64 and arm64 runners in AlmaLinux 9
   or 10 containers. Hosted build jobs have read-only permissions and no
   private signing keys.
3. On your own trusted signing workstation, run the local publisher for a
   successful build. It signs and verifies the RPMs, creates complete draft
   Releases and publishes them with signed manifests.
4. Download and verify release assets against the signed manifest. Generate
   compressed primary/filelists/other metadata with release URLs in the
   location base. Sign each repomd.xml locally.
5. Publish the signed metadata to the gh-pages branch after generation
   succeeds. GitHub Pages serves the already-signed static files.

A failed build or verification preserves the previously deployed Pages site.
Automatic cloud builds do not automatically sign or publish RPMs.

The website uses one shared signing identity for RPMs and signed metadata.
DNF checks both (`gpgcheck=1`, `repo_gpgcheck=1`).

## Storage

* RPM and SRPM files: GitHub Releases, versioned by package/version/revision.
* Pages: only gzip-compressed RPM metadata and small static files.
* Actions artifacts: seven-day retention.
* No binaries or SQLite metadata in Pages. The local publisher reports the actual
  website size and fails above a 900 MiB budget, below Pages' 1 GB limit.
* Only the selected version per package/channel is present in active metadata.
  Older releases remain available for deliberate manual rollback.

See [GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)
and [GitHub Releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases).

## Development

```sh
python3 -m unittest discover -s tests -v
PACKAGE=incus VERSION=7.0.2 RELEASE=1 EL_VERSION=10 ARCH=x86_64 \
  OUTPUT_DIR=out bash scripts/build-rpm.sh
```

The build example requires Docker on a native x86_64 host. The workflow
supplies matching native runner architectures. Test real container startup,
networking, storage and upgrades on EL hosts before broad rollout.
