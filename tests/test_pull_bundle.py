"""Pull helper tests simulate SSH/SCP and never contact a host or real installation."""

import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from unittest.mock import Mock

import pytest

from scripts import pull_bundle as pull


def make_bundle(path: Path) -> Path:
    (path / "wheels").mkdir(parents=True)
    for name in ("install.sh", "install_cli.py", "requirements.txt"):
        (path / name).write_text("test fixture\n")
    (path / "wheels/cerebro_engine-0.1.0-py3-none-any.whl").write_bytes(b"test wheel")
    return path


def authoritative_record(path: Path) -> dict:
    checksums = {
        file.relative_to(path).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()
        for file in path.rglob("*") if file.is_file()
    }
    manifest = "".join(f"{digest}  {name}\n" for name, digest in sorted(checksums.items())).encode("ascii")
    (path / "SHA256SUMS").write_bytes(manifest)
    return {
        "path": f"{pull.DEFAULT_REMOTE_DIR}/{path.name}",
        "name": path.name,
        "engine_version": "0.1.0",
        "wheel_sha256": checksums["wheels/cerebro_engine-0.1.0-py3-none-any.whl"],
        "requirements_sha256": checksums["requirements.txt"],
        "checksums_sha256": hashlib.sha256(manifest).hexdigest(),
    }


@pytest.fixture
def trusted_system_ancestors(monkeypatch):
    """Model root ownership hidden by the sandbox's system UID mapping."""
    original_lstat = Path.lstat

    def trusted_lstat(path):
        info = original_lstat(path)
        if path in (Path("/"), Path("/tmp")):
            fields = list(info)
            fields[4] = 0
            return os.stat_result(fields)
        return info

    monkeypatch.setattr(Path, "lstat", trusted_lstat)


@pytest.fixture
def transfer(tmp_path, monkeypatch, trusted_system_ancestors):
    remote = make_bundle(tmp_path / "remote/cerebro-ready")
    download_dir = tmp_path / "downloads"
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        if command[0] == "ssh":
            return subprocess.CompletedProcess(command, 0, json.dumps({"path": "/releases/cerebro-ready", "name": "cerebro-ready"}), "")
        if command[0] == "scp":
            shutil.copytree(remote, Path(command[-1]))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(pull.subprocess, "run", fake_run)
    monkeypatch.setattr(pull.Path, "home", lambda: tmp_path / "home")
    return remote, download_dir, calls


@pytest.mark.parametrize("source", ["-oProxyCommand=bad", "name@host;bad", "name@host bad", "name@$(bad)", "host", "root@host\n"])
def test_unsafe_source_rejected_before_network(monkeypatch, source):
    run = Mock()
    monkeypatch.setattr(pull.subprocess, "run", run)
    with pytest.raises(pull.PullError, match="Source"):
        pull.discover_bundle(source, "/releases")
    run.assert_not_called()


@pytest.mark.parametrize("directory", ["relative", "/releases/../private", "/releases with spaces", "/releases;bad", "/releases\n", "/"])
def test_unsafe_remote_directory_rejected_before_network(monkeypatch, directory):
    run = Mock()
    monkeypatch.setattr(pull.subprocess, "run", run)
    with pytest.raises(pull.PullError, match="Remote directory"):
        pull.discover_bundle("user@host", directory)
    run.assert_not_called()


@pytest.mark.parametrize("record", [[], {}, {"path": "/elsewhere/bundle", "name": "bundle"}, {"path": "/releases/../bad", "name": "../bad"}, {"path": "/releases/-unsafe", "name": "-unsafe"}])
def test_untrusted_remote_response_cannot_redirect_transfer(monkeypatch, record):
    monkeypatch.setattr(pull.subprocess, "run", Mock(return_value=subprocess.CompletedProcess([], 0, json.dumps(record))))
    with pytest.raises(pull.PullError):
        pull.discover_bundle("user@host", "/releases")


def test_metadata_command_quotes_remote_python_and_preserves_host_checks(monkeypatch):
    run = Mock(return_value=subprocess.CompletedProcess([], 0, '{"path":"/releases/bundle","name":"bundle"}'))
    monkeypatch.setattr(pull.subprocess, "run", run)
    assert pull.discover_bundle("user@192.0.2.2", "/releases") == ("/releases/bundle", "bundle")
    command = run.call_args.args[0]
    assert command[:7] == ["ssh", "-n", "-o", "ConnectTimeout=15", "-p", "2222", "user@192.0.2.2"]
    assert "StrictHostKeyChecking=no" not in command
    assert shlex.split(command[-1]) == ["python3", "-I", "-c", pull.REMOTE_DISCOVERY, "/releases"]
    assert not run.call_args.kwargs.get("shell", False)


def test_remote_selection_ignores_staging_incomplete_and_symlinks(tmp_path):
    old = make_bundle(tmp_path / "old")
    recent = make_bundle(tmp_path / "recent")
    staging = make_bundle(tmp_path / ".cerebro-bundle-staging")
    (tmp_path / "incomplete").mkdir()
    (tmp_path / "linked").symlink_to(recent, target_is_directory=True)
    os.utime(old, ns=(1, 1))
    os.utime(recent, ns=(2, 2))
    os.utime(staging, ns=(3, 3))
    result = subprocess.run([sys.executable, "-I", "-c", pull.REMOTE_DISCOVERY, str(tmp_path)], check=True, text=True, capture_output=True)
    assert json.loads(result.stdout) == {"path": str(recent), "name": "recent"}


def test_remote_selection_fails_without_complete_bundle(tmp_path):
    result = subprocess.run([sys.executable, "-I", "-c", pull.REMOTE_DISCOVERY, str(tmp_path)], text=True, capture_output=True)
    assert result.returncode != 0
    assert "No complete" in result.stderr


def test_download_preserves_prior_bundle_and_uses_private_new_copy(transfer):
    _, destination, calls = transfer
    first = pull.download_bundle("user@host", "/releases", destination)
    second = pull.download_bundle("user@host", "/releases", destination)
    assert first != second
    assert first.is_dir() and second.is_dir()
    assert first.stat().st_mode & 0o777 == 0o700
    assert all(not path.name.startswith(".cerebro-pull-") for path in destination.iterdir())
    scp = calls[1][0]
    assert scp[0] == "scp" and "user@host:/releases/cerebro-ready" in scp


@pytest.mark.parametrize("answer", ["n", "", "not now", None])
def test_decline_or_eof_leaves_bundle_and_prints_manual_command(transfer, monkeypatch, capsys, answer):
    _, destination, calls = transfer

    def respond(prompt):
        assert prompt == "Do you want to install? [y/N] "
        if answer is None:
            raise EOFError
        return answer

    monkeypatch.setattr("builtins.input", respond)
    assert pull.main(["--source", "user@host", "--remote-dir", "/releases", "--download-dir", str(destination)]) == 0
    assert [command[0] for command, _ in calls] == ["ssh", "scp"]
    bundle, = destination.iterdir()
    assert bundle.is_dir()
    output = capsys.readouterr().out
    assert "Manual installation: bash" in output
    assert str(bundle / "install.sh") in output
    assert "--prefix" in output and "--bin-dir" in output
    assert "Installation skipped" in output


@pytest.mark.parametrize("answer", ["y", "Y", "yes"])
def test_yes_installs_only_new_side_by_side_bundle(transfer, monkeypatch, capsys, answer):
    _, destination, calls = transfer
    monkeypatch.setattr("builtins.input", lambda prompt: answer)
    assert pull.main(["--source", "user@host", "--remote-dir", "/releases", "--download-dir", str(destination)]) == 0
    command = calls[-1][0]
    assert command[0] == "bash"
    assert Path(command[1]).name == "install.sh"
    assert "/.local/share/cerebro-tests/" in command[3]
    assert "/.local/bin/cerebro-tests/" in command[5]
    assert Path(command[1]).parent.name == Path(command[3]).name == Path(command[5]).name
    assert "Test CLI installed" in capsys.readouterr().out


@pytest.mark.parametrize("phase", ["ssh", "scp", "bash"])
def test_failure_never_reports_success_or_installs_after_failed_transfer(transfer, monkeypatch, capsys, phase):
    _, destination, calls = transfer
    working_run = pull.subprocess.run

    def failing_run(command, **kwargs):
        if command[0] == phase:
            raise subprocess.CalledProcessError(1, command)
        return working_run(command, **kwargs)

    monkeypatch.setattr(pull.subprocess, "run", failing_run)
    prompt = Mock(return_value="y")
    monkeypatch.setattr("builtins.input", prompt)
    assert pull.main(["--source", "user@host", "--remote-dir", "/releases", "--download-dir", str(destination)]) == 1
    output = capsys.readouterr()
    assert "Test CLI installed" not in output.out
    assert "failed" in output.err
    if phase != "bash":
        prompt.assert_not_called()
        assert not any(command[0] == "bash" for command, _ in calls)
        assert not destination.exists() or list(destination.iterdir()) == []


@pytest.mark.parametrize("damage", ["missing-installer", "missing-wheels", "symlink", "fifo"])
def test_invalid_download_is_not_published_or_installed(transfer, monkeypatch, damage):
    remote, destination, _ = transfer
    working_run = pull.subprocess.run

    def damaged_run(command, **kwargs):
        result = working_run(command, **kwargs)
        if command[0] == "scp":
            local = Path(command[-1])
            if damage == "missing-installer":
                (local / "install.sh").unlink()
            elif damage == "missing-wheels":
                shutil.rmtree(local / "wheels")
            elif damage == "symlink":
                (local / "outside").symlink_to(remote)
            else:
                os.mkfifo(local / "fifo")
        return result

    monkeypatch.setattr(pull.subprocess, "run", damaged_run)
    prompt = Mock()
    monkeypatch.setattr("builtins.input", prompt)
    assert pull.main(["--source", "user@host", "--remote-dir", "/releases", "--download-dir", str(destination)]) == 1
    prompt.assert_not_called()
    assert list(destination.iterdir()) == []


def test_download_directory_symlink_rejected(transfer, tmp_path):
    _, _, calls = transfer
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(pull.PullError, match="Unsafe download"):
        pull.download_bundle("user@host", "/releases", link)
    assert [command[0] for command, _ in calls] == ["ssh"]
    assert list(real.iterdir()) == []


def test_root_refused_before_network(monkeypatch):
    run = Mock()
    monkeypatch.setattr(pull.subprocess, "run", run)
    monkeypatch.setattr(pull.os, "geteuid", lambda: 0)
    assert pull.main(["--source", "user@host"]) == 1
    run.assert_not_called()


def test_help_never_contacts_network(monkeypatch, capsys):
    run = Mock()
    monkeypatch.setattr(pull.subprocess, "run", run)
    with pytest.raises(SystemExit) as exc:
        pull.main(["--help"])
    assert exc.value.code == 0
    assert "--source" in capsys.readouterr().out
    run.assert_not_called()


def test_published_bundle_is_private_even_when_remote_is_writable(transfer):
    remote, destination, _ = transfer
    remote.chmod(0o777)
    destination.mkdir(mode=0o755)
    published = pull.download_bundle("user@host", "/releases", destination)
    assert published.stat().st_mode & 0o777 == 0o700
    assert destination.stat().st_mode & 0o777 == 0o755


@pytest.mark.parametrize("unsafe", ["symlink", "fifo"])
def test_remote_selection_rejects_nested_unsafe_entries(tmp_path, unsafe):
    safe = make_bundle(tmp_path / "safe")
    dangerous = make_bundle(tmp_path / "dangerous")
    if unsafe == "symlink":
        (dangerous / "linked-data").symlink_to(safe, target_is_directory=True)
    else:
        os.mkfifo(dangerous / "fifo")
    os.utime(safe, ns=(1, 1))
    os.utime(dangerous, ns=(2, 2))
    result = subprocess.run([sys.executable, "-I", "-c", pull.REMOTE_DISCOVERY, str(tmp_path)], check=True, text=True, capture_output=True)
    assert json.loads(result.stdout)["path"] == str(safe)


def test_interrupt_after_download_does_not_install(transfer, monkeypatch):
    _, destination, calls = transfer

    def interrupted(prompt):
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupted)
    assert pull.main(["--source", "user@host", "--remote-dir", "/releases", "--download-dir", str(destination)]) == 130
    assert [command[0] for command, _ in calls] == ["ssh", "scp"]
    assert len(list(destination.iterdir())) == 1


def test_default_source_uses_user_supplied_development_computer(transfer, monkeypatch):
    _, destination, calls = transfer
    remote = transfer[0]
    record = authoritative_record(remote)

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        if command[0] == "ssh":
            assert command[6] == "ilija@100.65.30.51"
            assert shlex.split(command[-1]) == [
                "python3", "-I", "-c", pull.AUTHORITATIVE_DISCOVERY, pull.DEFAULT_REMOTE_DIR,
            ]
            return subprocess.CompletedProcess(command, 0, json.dumps(record))
        shutil.copytree(remote, Path(command[-1]))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(pull.subprocess, "run", fake_run)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert pull.main(["--download-dir", str(destination)]) == 0
    assert calls[1][0][-2] == "ilija@100.65.30.51:" + pull.DEFAULT_REMOTE_DIR + "/cerebro-ready"


@pytest.mark.parametrize("failure", ["Missing current.json", "Stale release source", "Candidate checksum mismatch"])
def test_default_discovery_never_falls_back_to_legacy_candidates(monkeypatch, tmp_path, failure):
    run = Mock(side_effect=subprocess.CalledProcessError(1, ["ssh"], stderr=failure))
    monkeypatch.setattr(pull.subprocess, "run", run)
    with pytest.raises(pull.PullError, match=failure):
        pull.download_bundle("user@host", pull.DEFAULT_REMOTE_DIR, tmp_path / "downloads")
    run.assert_called_once()
    assert not (tmp_path / "downloads").exists()


def test_authoritative_discovery_uses_root_verifier(tmp_path):
    dist = tmp_path / "dist"
    old = make_bundle(dist / "cerebro-old")
    designated = make_bundle(dist / "cerebro-designated")
    record = authoritative_record(designated)
    os.utime(designated, ns=(1, 1))
    os.utime(old, ns=(10, 10))
    authority = tmp_path / "scripts/release_candidate.py"
    authority.parent.mkdir()
    command = [sys.executable, "-I", "-c", pull.AUTHORITATIVE_DISCOVERY, str(dist)]
    rejected = subprocess.run(command, capture_output=True, text=True)
    assert rejected.returncode != 0
    assert "verifier is missing" in rejected.stderr
    fields = (
        designated.name, record["engine_version"], "a" * 40,
        *(record[key] for key in pull.AUTHORITY_DIGESTS), "assets 1.3.0",
    )
    authority.write_text(
        "import sys\nassert sys.argv[1:] == ['verify']\n"
        f"print({'|'.join(fields)!r})\n"
    )
    selected = subprocess.run(command, check=True, capture_output=True, text=True)
    assert json.loads(selected.stdout) == {**record, "path": str(designated)}


@pytest.mark.parametrize("relative", ["install.sh", "wheels/cerebro_engine-0.1.0-py3-none-any.whl",
                                      "requirements.txt", "SHA256SUMS", "extra-file"])
def test_default_pull_refuses_modified_payload_after_discovery(transfer, monkeypatch, relative):
    remote, destination, calls = transfer
    record = authoritative_record(remote)

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        if command[0] == "ssh":
            return subprocess.CompletedProcess(command, 0, json.dumps(record))
        downloaded = Path(command[-1])
        shutil.copytree(remote, downloaded)
        (downloaded / relative).write_bytes(b"unexpected content")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(pull.subprocess, "run", fake_run)
    with pytest.raises(pull.PullError, match="checksum|SHA256SUMS|unexpected files"):
        pull.download_bundle("user@host", pull.DEFAULT_REMOTE_DIR, destination)
    assert not list(destination.iterdir())


@pytest.mark.parametrize("diagnostic", [
    "Permission denied (publickey,password).",
    "Connection refused",
    "Host key verification failed.",
    "No complete Cerebro bundles found",
    "",
    "   ",
])
def test_ssh_failure_shows_diagnostic_without_dumping_remote_program(monkeypatch, capsys, diagnostic):
    def failed_ssh(command, **kwargs):
        raise subprocess.CalledProcessError(255, command, stderr=diagnostic)

    monkeypatch.setattr(pull.subprocess, "run", failed_ssh)
    prompt = Mock()
    monkeypatch.setattr("builtins.input", prompt)
    assert pull.main([]) == 1
    error = capsys.readouterr().err
    assert "ilija@100.65.30.51 on port 2222 (exit 255)" in error
    assert (diagnostic.strip() or "No diagnostic message returned by SSH.") in error
    assert "import json" not in error
    prompt.assert_not_called()


def test_ssh_timeout_identifies_host_without_dumping_remote_program(monkeypatch, capsys):
    def timed_out(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 120)

    monkeypatch.setattr(pull.subprocess, "run", timed_out)
    assert pull.main([]) == 1
    error = capsys.readouterr().err
    assert "timed out for ilija@100.65.30.51 on port 2222 after 120 seconds" in error
    assert "import json" not in error


@pytest.mark.parametrize("port", [0, -1, 65536, "2222", True])
def test_invalid_port_is_rejected_before_network(monkeypatch, port):
    run = Mock()
    monkeypatch.setattr(pull.subprocess, "run", run)
    with pytest.raises(pull.PullError, match="SSH port"):
        pull.discover_bundle("user@host", "/releases", port)
    run.assert_not_called()


def test_custom_port_is_used_for_both_ssh_and_scp(transfer, monkeypatch):
    _, destination, calls = transfer
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert pull.main(["--source", "user@host", "--remote-dir", "/releases",
                      "--download-dir", str(destination), "--port", "2200"]) == 0
    ssh, scp = (command for command, _ in calls)
    assert ssh[ssh.index("-p") + 1] == "2200"
    assert scp[scp.index("-P") + 1] == "2200"
