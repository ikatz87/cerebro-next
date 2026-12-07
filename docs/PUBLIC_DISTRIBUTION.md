# Public distribution

Versioned prerelease installers and their signed assets are distributed through
GitHub Releases for `ikatz87/cerebro-next`. The offline bundles and development
VM delivery remain available.

## Install or upgrade

Use the approved endpoint and a published tag:

```sh
curl -fsSL "$CEREBRO_INSTALL_URL/install.sh" | sh
curl -fsSL https://github.com/ikatz87/cerebro-next/releases/download/v1.0.0-alpha.4/install.sh | sh -s -- --version v1.0.0-alpha.4
curl -fsSL "$CEREBRO_INSTALL_URL/install.sh" | sh -s -- --prefix /absolute/path --verbose
```

`CEREBRO_INSTALL_URL` is the official HTTPS base URL once published. The first
command selects the latest stable release. The second selects Alpha 4 once published. Pass the original prefix for a
custom installation. A supported active
DIST-1 installation is upgraded in place. The default prefix is
`~/.local/share/cerebro-next-private`. Installation requires no sudo.

Cerebro verifies the installation and launcher paths independently. It
treats group-writable ancestors as unverified without consulting account
databases. If the standard location cannot be used, a fresh default install
selects `~/.cerebro-next-private`. An existing installation stays at its
recorded prefix.

On Ubuntu with user-owned mode 775 launcher directories, explicitly authorize
clearing only the group-write bit from `~/.local` and `~/.local/bin`:

```sh
curl -fsSL https://github.com/ikatz87/cerebro-next/releases/download/v1.0.0-alpha.4/install.sh |
  sh -s -- --version v1.0.0-alpha.4 --fix-launcher-permissions
```

The option verifies the paths, ownership, ACLs and launcher collisions before
changing a mode. It leaves `~/.local/share`, HOME, shell startup files and
unrelated launchers untouched. It requires no sudo. Permission tightening
already completed is kept if a later installation step fails. An older
standard installation under a still group-writable `~/.local/share` needs
a separately secured prefix before it can be upgraded by this installer.

Registered launchers work in the current shell, new login sessions and
agent processes that include `~/.local/bin` on PATH. For a Hermes runner with
a separate PATH, use the registered launcher by absolute path in its command
configuration. When public registration is unavailable, the installer prints
a command for using the private launcher directory in the current shell.

The bootstrap requires 64-bit Linux on x86_64 or ARM64 with glibc 2.34+,
Python 3.11+, curl, OpenSSL and sha256sum. It verifies the release manifest
using a pinned publisher key, verifies the downloaded archive before
extraction, then delegates bundle and runtime verification to DIST-1. It
reports a private diagnostic log on failure. Use `--verbose` to show the
download and installation diagnostics.

Use the [offline installation and lifecycle guide](INSTALLATION_A5.md) for
rollback, runtime verification, recovery, uninstall and offline reinstallation.
Uninstall removes managed public launchers and retains the private recovery manager. Recovery data and existing authorizations belong to the existing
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
  --tag v1.0.0-alpha.4 --prerelease \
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
