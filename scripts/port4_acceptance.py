"""Run independent PORT-4 offline packaging acceptance using disposable paths only."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import multiarch_bundle as release  # noqa: E402


PROBE = """import sqlite3, ssl, sys
import _cffi_backend, cryptography, pydantic_core, rpds, mcp
from cryptography.hazmat.primitives import hashes
from pydantic import BaseModel
class Record(BaseModel):
    value: int
assert Record(value='42').value == 42
assert rpds.HashTrieMap({'answer': 42})['answer'] == 42
assert hashes.Hash(hashes.SHA256()).finalize().hex().startswith('e3b0c442')
with sqlite3.connect(':memory:') as db:
    assert db.execute('select 42').fetchone()[0] == 42
assert ssl.create_default_context().verify_mode == ssl.CERT_REQUIRED
print(sys.version, sqlite3.sqlite_version, ssl.OPENSSL_VERSION)
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--other-bundle", required=True, type=Path)
    parser.add_argument("--other-sha256", required=True)
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    other = args.other_bundle.resolve()
    data = release.verify(bundle, args.sha256)
    other_data = release.verify(other, args.other_sha256)
    release.installer.check_platform(data["target"])
    assert data["target"]["architecture"] != other_data["target"]["architecture"]
    assert data["wheel_sha256"] == other_data["wheel_sha256"]
    with tempfile.TemporaryDirectory(prefix="cerebro-port4-acceptance-") as temporary:
        root = Path(temporary)
        rejected = root / "incompatible"
        try:
            release.installer.install(other, args.other_sha256, rejected)
        except ValueError as error:
            assert "Incompatible target" in str(error), str(error)
        else:
            raise AssertionError("Incompatible architecture was accepted.")
        assert not rejected.exists()
        prefix = root / "installation"
        release.installer.install(bundle, args.sha256, prefix)
        python = prefix / "releases" / data["candidate"] / "venv/bin/python"
        environment = release.installer._environment()
        subprocess.run([str(python), "-I", "-B", "-c", PROBE], env=environment, check=True)
        subprocess.run([str(python), "-I", "-m", "pip", "--isolated", "check"], env=environment, check=True)
        subprocess.run([str(prefix / "bin/cerebro-next"), "--version"], env=environment, check=True)
        release.installer.uninstall(prefix)
        assert not list((prefix / "releases").iterdir())
        assert (prefix / "workspace").is_dir()
    assert not root.exists()
    print(json.dumps({"status": "OVERALL PASS", "architecture": data["target"]["architecture"],
                      "candidate": data["candidate"], "sha256": args.sha256,
                      "incompatible_platform_rejected_without_writes": True,
                      "shared_application_wheel": True, "disposable_cleanup": "PASS"}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
