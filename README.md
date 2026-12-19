# ControlNo.de Repo

Public RPM packaging for Enterprise Linux 10, initially for Incus.
Binary and source RPMs are stored in GitHub Releases. GitHub Pages contains
only signed repository metadata, public keys, configuration files, and an
installation page. GitHub Actions performs builds, signing, publication and deployment. No
administrator-operated signing server, long-lived private key or Actions Secret
is required.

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

Each channel supports Enterprise Linux 10 on x86_64 and aarch64
(6 repository views). Identical versions shared by multiple channels
are built once per platform and use the same signed Release assets.

Incus currently tracks the upstream 7.0 LTS series. **Check the host
requirements:** Incus 7 requires Linux 6.12 or later and LXC 6.0 or later.
Builds fail if dependencies cannot be resolved. On EL10, verify the actual
host configuration,
SELinux policy, storage and networking before production use. The
Incus build uses its signed upstream source and unmodified Makefile (`make deps`,
`make build`). The recipe runs upstream Go unit tests and a separate test of the
installed RPM in a fresh AlmaLinux 10 VM, with SELinux enforcing. Publication
requires daemon startup, unprivileged container lifecycle, DNS and bridge
connectivity, and persistent dir storage to pass on both architectures.
This is not the full upstream privileged integration suite and does not test
Incus-managed virtual machines, clusters, or every storage/network backend.

## Installation (after first successful publication)

The repository site is https://rpm.repo.controlno.de/.

Each publishing run generates a disposable OpenPGP key in its temporary runner.
RPMs and repomd.xml retain native OpenPGP signatures. An OIDC-backed Sigstore
signature binds each release manifest and the active public keyring to the
main-branch publication workflow. Neither the temporary key nor any other
private key is exported to GitHub storage.

On a client, install Cosign v3 from a trusted distribution. Review and run
the keyring refresh script from this repository. This verifies the exact
GitHub workflow identity before trusting the current public keyring.

```sh
sudo dnf install -y epel-release dnf-plugins-core
sudo dnf config-manager --set-enabled crb
bash scripts/refresh-keyring.sh https://rpm.repo.controlno.de lts 10
sudo dnf install incus
# Follow upstream host setup: reserve a non-overlapping root subuid/subgid range
# of at least 10 million IDs when newuidmap/newgidmap are installed.
sudo systemctl enable --now incus
sudo incus admin init
```

Choose lts/latest/testing as appropriate for EL10. Before later updates,
run `bash scripts/refresh-keyring.sh` (or pass your custom Pages URL).
The script can be distributed with Ansible to existing RPM clients.
It only refreshes authenticated public keys; it does not operate a service.

DNF keeps both gpgcheck and repo_gpgcheck enabled. The repo configuration
references a local verified public keyring rather than importing a new key
from the repository URL without checking its provenance.
The current metadata key changes when new metadata is published. When there
is no relevant version or channel change, the scheduled workflow skips
metadata publication. Old RPM release keys are included while those
releases remain selected. A compromised publishing workflow could still
produce malicious packages; protect the default branch and its workflow.

## Initial administrator setup

Enable GitHub Pages with **GitHub Actions** as the source in
[Pages settings](https://github.com/ControlNodeService/Repo/settings/pages).
All build and publishing credentials are supplied automatically by GitHub;
the Sigstore signer uses GitHub Actions' OIDC identity. No Actions Secrets,
PAT, external signing server or SSH key upload is needed.
The public repository and keyring can be downloaded without GitHub login.

For `rpm.repo.controlno.de`, set the custom domain and DNS CNAME pointing to
`controlnodeservice.github.io`. Enable HTTPS when available. The workflow
reads the configured Pages base URL automatically.

## Packaging additional software

Add a directory under `packages/<name>/`, containing a `package.json`,
build script and RPM spec. The build script runs in a native AlmaLinux 10
container appropriate for the requested architecture.

```json
{
  "name": "example",
  "upstream": "owner/project",
  "lts_series": "2.4",
  "release": 1,
  "testing": null,
  "platforms": {"el": ["10"], "arch": ["x86_64", "aarch64"]},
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
An optional `runtime_test_script` path under the package directory adds a
mandatory post-build check before publication; other recipes retain their own
build and installation smoke tests.

Set `testing` to an object such as
`{"version":"7.7.0","release":2}` to test a packaging revision independently.
The current Incus recipe expects signed stable source archives; prerelease
archives need explicit recipe adaptation. Bump the recipe release integer
for changes to a previously published version. Do not replace a published
RPM with different content under the same version and release.

## Release pipeline

Daily schedule: 03:27 UTC. Recipe or script changes also trigger builds.

1. Resolve versions and freeze a native build matrix.
2. Build and smoke-test missing RPMs in native AlmaLinux containers without signing or write privileges.
   If a package recipe specifies `runtime_test_script`, run it on the build runner before
   uploading the artifacts. Incus uses a verified AlmaLinux 10 cloud VM; KVM when available,
   otherwise QEMU TCG. A failing test blocks that release, preserving the prior published version.
3. Generate a new temporary OpenPGP key inside the GitHub-hosted publishing job.
4. Sign complete per-EL RPM releases, sign each manifest using Sigstore keyless signing,
   and publish the manifest, its signature bundle, public key and RPM/SRPM assets.
5. Verify the Sigstore identity and manifest checksums for every selected release.
   Verify RPM signatures against each release's authenticated public key.
6. Generate and OpenPGP-sign all repository metadata. Export only the public
   keyring containing the current metadata key and selected RPM signing keys.
   Authenticate that public keyring using Sigstore.
7. Delete the runner's private keyring and deploy the static Pages artifact.

The verified keyring is refreshed by clients whenever metadata keys change.
A failed verification prevents publishing new metadata. No signing host is
maintained by the repository operator. Existing deployments are retained
when the workflow fails.

## Storage

* RPM and SRPM files: GitHub Releases, versioned by package/version/revision.
* Pages: only gzip-compressed RPM metadata and small static files.
* Actions artifacts: two-day retention.
* No binaries or SQLite metadata in Pages. The publication job reports the actual
  website size and fails above a 900 MiB budget, below Pages' 1 GB limit.
* Only the selected version per package/channel is present in active metadata.
  Older releases remain available for deliberate manual rollback.

See [GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)
and [GitHub Releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases).

## Development

```sh
python3 -m unittest discover -s tests -v
PACKAGE=incus VERSION=7.0.2 RELEASE=2 EL_VERSION=10 ARCH=x86_64 \
  OUTPUT_DIR=out bash scripts/build-rpm.sh
```

The build example requires Docker on a native x86_64 host. The workflow
supplies matching native runner architectures. To run the additional Incus runtime
checks use the same environment and `bash scripts/test-rpm.sh` on an Ubuntu
24.04 runner. Test upgrades, clusters, VM workloads and other storage/network
backends on your own EL hosts before broad rollout.
