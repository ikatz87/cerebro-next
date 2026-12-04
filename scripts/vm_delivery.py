"""Deliver the selected candidate's DIST-1 x86_64 bundle to the configured VM."""

import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import multiarch_bundle as release  # noqa: E402
import next_candidate as legacy  # noqa: E402


def selected_bundle(project):
    """Use the authoritative Next identity and its sealed DIST-1 release record."""
    selected = legacy.verify(project, project / ".artifacts/next")
    root = project / ".artifacts/dist1/candidates" / selected["candidate"]
    legacy._private_directory(root)
    records = json.loads((root / "release.json").read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("Invalid DIST-1 release records.")
    matches = [record for record in records if isinstance(record, dict) and record.get("path") == "linux-x86_64"]
    if len(matches) != 1:
        raise ValueError("Expected exactly one DIST-1 x86_64 release record.")
    record = matches[0]
    digest = record.get("sha256")
    if not isinstance(digest, str) or not legacy.HEX.fullmatch(digest):
        raise ValueError("Invalid DIST-1 bundle digest.")
    bundle = root / "linux-x86_64"
    legacy._private_directory(bundle)
    verified = release.verify(bundle, digest)
    if ({**verified, "path": "linux-x86_64"} != record or verified["format"] != 4
            or verified["candidate"] != selected["candidate"]
            or verified["source_commit"] != selected["source_commit"]
            or verified["target"]["architecture"] != "x86_64"):
        raise ValueError("DIST-1 bundle differs from the selected candidate or release record.")
    return verified


def transfer(project, host, *, print_only=False):
    if not legacy.HOST.fullmatch(host):
        raise ValueError("Use an SSH host or user@host without SSH options.")
    selected = selected_bundle(project)
    destination = shlex.quote(str(legacy.REMOTE_BUNDLE))
    result = {**selected, "host": host, "destination": str(legacy.REMOTE_BUNDLE)}
    if print_only:
        return result
    helper = (project / "scripts/publish_vm_bundle.py").read_bytes()
    ssh = ["ssh", *legacy.SSH_OPTIONS, "--", host]
    outcome = subprocess.run([*ssh, f"python3 -I - stage {destination} --next"], input=helper,
                             stdout=subprocess.PIPE, check=True)
    stage = outcome.stdout.decode("utf-8").strip()
    path = Path(stage)
    if (not legacy.SAFE_REMOTE_PATH.fullmatch(stage) or ".." in path.parts or stage != str(path)
            or path.parent != legacy.REMOTE_BUNDLE.parent
            or not re.fullmatch(r"\.cerebro-incoming-[0-9a-f]{32}", path.name)):
        raise ValueError("The VM returned an invalid DIST-1 staging directory.")
    subprocess.run(["scp", *legacy.SSH_OPTIONS, "-r", "--", f"{selected['path']}/.", f"{host}:{stage}/"], check=True)
    if selected_bundle(project) != selected:
        raise ValueError("The selected DIST-1 candidate changed during transfer. The active VM bundle was preserved.")
    subprocess.run([*ssh, f"python3 -I - publish {destination} {shlex.quote(stage)} {selected['sha256']} --next"],
                   input=helper, check=True, stdout=sys.stderr)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--print", "--dry-run", action="store_true", dest="print_only",
                        help="Verify and preview locally, without SSH/SCP or VM writes.")
    parser.add_argument("--legacy-next", action="store_true", help="Deliver the legacy Next testing bundle instead.")
    skills = parser.add_mutually_exclusive_group()
    skills.add_argument("--skill-only", action="store_true", help="Deliver only the CT-02 Agent Skill sidecar.")
    skills.add_argument("--with-skill", action="store_true", help="Deliver application and separate CT-02 sidecar.")
    args = parser.parse_args()
    if args.skill_only and args.legacy_next:
        parser.error("--skill-only cannot be combined with --legacy-next")
    try:
        def application(print_only):
            if args.legacy_next:
                return legacy.transfer(legacy.PROJECT, legacy.PROJECT / ".artifacts/next", args.host,
                                       print_only=print_only)
            return transfer(legacy.PROJECT, args.host, print_only=print_only)

        if args.skill_only or args.with_skill:
            import skill_sidecar

            with skill_sidecar.prepared(legacy.PROJECT, args.host) as (record, root):
                result = {"skill": record}
                if args.with_skill:
                    result["application"] = application(True)
                if not args.print_only:
                    if args.with_skill:
                        result["application"] = application(False)
                    skill_sidecar.transfer(legacy.PROJECT, record, root)
        else:
            result = application(args.print_only)
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(f"VM delivery failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
