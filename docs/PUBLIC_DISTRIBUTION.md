# Public distribution

Versioned prerelease installers and their signed assets are distributed through
GitHub Releases for `ikatz87/cerebro-next`. The offline bundles and development
VM delivery remain available.

## Install or upgrade

Once a stable release built with BTS-DEV-001 is published, use its
publisher-pinned bootstrap from the approved release repository. For a
prerelease, use the matching release asset and append `-s -- --version TAG`
to `sh`.

```sh
curl -fsSL https://github.com/ikatz87/cerebro-next/releases/latest/download/install.sh | sh
```

For offline installation, obtain that trusted script, the signed release
manifest (`cerebro-release.json`), its detached signature
(`cerebro-release.json.sig`), and the archive for your architecture in one
directory. Run the following command from that directory.

```sh
sh ./install.sh --offline .
```

Both commands select Linux x86_64 or ARM64 and require 64-bit glibc 2.34+.
They use standard Linux shell utilities, tar, gzip and sha256sum.
Online transport also uses curl. Host Python 3.11+ and OpenSSL can start
verification. If either is unavailable the bootstrap verifies the architecture
archive and the embedded CPython against the hashes pinned in the trusted
script. Without the OpenSSL command it uses the verified archive's bundled
cryptography libraries. Both paths verify the signed manifest with the pinned publisher
key, then check the archive, bundle and runtime. The application uses its
private Python and bundled wheels. A failure prints diagnostics. Use
`--verbose` for details.

A fresh default installation creates `~/.cerebro/app` with a private runtime.
A single existing legacy default prefix is retained in place. If more than
one location exists, inspect the paths reported by the installer and use
`--prefix /absolute/path` to select the intended installation. The installer
uses verified public launchers when available and otherwise prints the
absolute private executable. Neither command requires shell configuration,
XDG changes, sudo, or manual dependency installation.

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
