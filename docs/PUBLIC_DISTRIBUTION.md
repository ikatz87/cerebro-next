# Public distribution

Versioned prerelease installers and their signed assets are distributed through
GitHub Releases for `ikatz87/cerebro-next`. The offline bundles and development
VM delivery remain available.

## Install or upgrade

Use the approved endpoint and a published tag:

```sh
curl -fsSL "$CEREBRO_INSTALL_URL/install.sh" | sh
curl -fsSL https://github.com/ikatz87/cerebro-next/releases/download/v1.0.0-alpha.2/install.sh | sh -s -- --version v1.0.0-alpha.2
curl -fsSL "$CEREBRO_INSTALL_URL/install.sh" | sh -s -- --prefix /absolute/path --verbose
```

`CEREBRO_INSTALL_URL` is the official HTTPS base URL once published. The first
command selects the latest stable release. The second selects Alpha 2 once published. Pass the original prefix for a custom installation. A supported active
DIST-1 installation is upgraded in place. The default prefix is
`~/.local/share/cerebro-next-private`. Installation requires no sudo.

Existing user-owned directories such as `~/.local/share` and `~/.local/bin`
may be mode 775 on systems with a local user-private group. The installer
checks primary and supplementary membership, shadow group credentials and
directory access ACLs. It leaves existing directory permissions unchanged.
Shared groups, unsupported identity providers and ambiguous membership are
rejected as installation ancestors. For a fresh installation using the
defaults, unverifiable group membership selects the private location
`~/.cerebro-next-private`. For example, Ubuntu normally restricts access to
`/etc/gshadow`. The installer keeps launchers in the private prefix, configures
its `bin` ahead of other PATH entries for supported shells, and prints the full
launcher path. Explicit prefixes are validated as supplied and an existing
installation is never moved. An alternate default installation is reused for
upgrade and management. The account check assumes consistent local records
and no active group credentials issued outside the account configuration or
retained from earlier membership.

The bootstrap requires 64-bit Linux on x86_64 or ARM64 with glibc 2.34+,
Python 3.11+, curl, OpenSSL and sha256sum. It verifies the release manifest
using a pinned publisher key, verifies the downloaded archive before
extraction, then delegates bundle and runtime verification to DIST-1. It
reports a private diagnostic log on failure. Use `--verbose` to show the
download and installation diagnostics.

Use the [offline installation and lifecycle guide](INSTALLATION_A5.md) for
rollback, runtime verification, recovery, uninstall and offline reinstallation.
The application launcher and recovery manager are intentionally retained after
uninstall. Recovery data and existing authorizations belong to the existing
installation and workspace state.

## Prepare and sign

Build both DIST-1 bundles from the same reviewed commit using the
[DIST-1 workflow](testing/DIST1_RUNTIME_LIFECYCLE.md). Use a new output directory
under a private staging parent. The public bootstrap is a generated standalone
`install.sh` artifact. The repository's root `install.sh` is the source checkout
installer.

Use the existing owner-controlled publisher key from its private directory
outside the repository. Keep private key material and passphrases out of Git,
release artifacts, logs and CI secrets. Check the resulting public key
fingerprint against the retained production fingerprint before creating a draft.

Prepare the archives, signed manifest and bootstrap together. OpenSSL prompts
for the signing key's passphrase. Omit `--prerelease` for a stable release.

```sh
python3 -I scripts/release_assets.py prepare \
  --release-directory .artifacts/dist1/candidates/ng-SOURCE_COMMIT \
  --output /private/staging/NEW-ASSET-DIRECTORY \
  --tag v1.0.0-alpha.2 --prerelease \
  --signing-key /secure/offline/cerebro-release-private.pem

python3 -I scripts/release_assets.py verify-public \
  --manifest /private/staging/NEW-ASSET-DIRECTORY/cerebro-release.json \
  --signature /private/staging/NEW-ASSET-DIRECTORY/cerebro-release.json.sig \
  --public-key /secure/offline/cerebro-release-public.pem
```

The signed manifest binds the repository, exact tag, prerelease policy, source
commit, architecture and SHA-256 digests of each archive and bundle manifest.
The existing private release preparation remains available without signing
options.

## Publish after owner approval

1. Approve the public repository or distribution destination and a stable
   HTTPS URL serving the generated `install.sh` directly. Review the pinned
   key fingerprint against the independently retained owner key. Use the
   approved URL in the README.
2. Create the exact signed tag on the signed source commit. Attach both
   `cerebro-<commit>-linux-<arch>.tar.gz` files, `cerebro-release.json` and
   `cerebro-release.json.sig` to that GitHub Release. Mark Alpha releases as
   prereleases. The default installer requires a publicly visible stable
   release. Test Alpha with its explicit tag.
3. Host the matching generated bootstrap at the approved endpoint. Verify
   anonymous download and run the public command on both supported
   architectures before announcing the release. The HTTPS endpoint is the
   initial trust root for `curl | sh`. Protect its publication credentials
   separately from the signing key.

For normal key rotation, publish the new public key fingerprint through the
official channel and regenerate the bootstrap with the new key. Confirm its
fingerprint and test it before replacing the endpoint. A bootstrap pins one
key. Older tags remain verifiable with their original trusted bootstrap, so
retain that bootstrap at a documented versioned endpoint during planned
rotation. For a compromised key, retire the old bootstrap and signatures and
publish freshly reviewed releases or separately authorized replacement
signatures. Treat previously downloaded bootstraps using that key as
untrusted and direct users to fetch the updated official script.
