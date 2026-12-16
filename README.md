# ControlNo.de Repo

Public RPM packaging for Enterprise Linux 9 and 10, initially for Incus.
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
bash scripts/refresh-keyring.sh https://controlnodeservice.github.io/Repo lts 10
sudo dnf install incus
sudo systemctl enable --now incus
sudo incus admin init
```

Use EL9 or EL10 and lts/latest/testing as appropriate. Before later updates,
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

For `repo.controlno.de`, set the custom domain and DNS CNAME pointing to
`controlnodeservice.github.io`. Enable HTTPS when available. The workflow
reads the configured Pages base URL automatically.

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

Daily schedule: 03:27 UTC. Recipe or script changes also trigger builds.

1. Resolve versions and freeze a native build matrix.
2. Build and smoke-test missing RPMs in AlmaLinux containers without signing or write privileges.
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
PACKAGE=incus VERSION=7.0.2 RELEASE=1 EL_VERSION=10 ARCH=x86_64 \
  OUTPUT_DIR=out bash scripts/build-rpm.sh
```

The build example requires Docker on a native x86_64 host. The workflow
supplies matching native runner architectures. Test real container startup,
networking, storage and upgrades on EL hosts before broad rollout.
