# Internal BTS clean-install candidate — 1.0.0a5.dev1

Start with `REAL_TEST.txt` at the repository or bundle root. It contains the
current checklist and pending verification status. In the repository, this
guide is `docs/testing/NEXT_TESTER_README.md`. The builder also places it at
the bundle root as `TESTER_README.md`.

Ilija approves the full source commit, package preparation and the trial on
the VM. After build authorization, the package preparer uses the approved
source and existing locked offline inputs from the source tree. Hermes
performs the independent verification. Only the trial on the exact approved
package is eligible for installation. Candidate preparation is deferred.

```sh
python3.12 -I scripts/multiarch_bundle.py build --internal-bts \
  --expected-source-commit REVIEWED_FULL_COMMIT_SHA \
  --wheel-source /path/to/locked-wheelhouse --runtime-source /path/to/locked-runtime
```

## Verify the delivered package

Use the delivered, unpacked internal BTS `linux-x86_64` bundle with its
private runtime, on Linux x86_64 with glibc 2.34 or newer. Obtain the expected
SHA-256 of `SHA256SUMS` separately through a trusted channel. With Python 3.12
available for the verification step, use the verifier from reviewed source.
It is also shipped at the bundle root for use after independently validating
its integrity.

```sh
python3.12 -I /path/to/reviewed-source/scripts/multiarch_bundle.py verify --internal-bts \
  --bundle /path/to/linux-x86_64 --sha256 TRUSTED_BUNDLE_SHA256
```

Compare the verified source commit to Ilija's approved full SHA and check the
reported target and version. Stop if a package, approval or trusted digest is
missing, if any identity differs, or if verification fails.

## Install once on a clean target

Use the already delivered local bundle. Run this one offline command as the
ordinary installing user from any directory, after confirming the target has
no existing Cerebro installation. If an installation exists, stop and
preserve it and its data.

```sh
/path/to/linux-x86_64/cerebro-install --sha256 TRUSTED_BUNDLE_SHA256 --human
```

System launchers can require a separate administrator confirmation. Stop
without that approval or on a launcher conflict. Activation can fail and
leave a private installation in place. Preserve it and record the outcome.
Use the active launchers or the absolute private launcher paths printed by
the installer. Expect `cerebro --version` to report `1.0.0a5.dev1` and
`cerebro-manage status --human` to report the installation. Workspace init is
a separate action with its own confirmation. Follow the checklist in
`REAL_TEST.txt` for the Recovery safeguards and evidence record.

Historical procedures and results remain in the original documents at commit
`0dfe1aa303690070611d88040b6982c922b6c738` (`REAL_TEST.txt` and
`docs/testing/NEXT_TESTER_README.md`).
