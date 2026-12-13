"""Focused modeled lifecycle, corruption, reference retention and crash-recovery tests."""

import errno
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
from uuid import uuid4

import pytest

from scripts import dist_install as dist
from scripts import multiarch_bundle as builder

rt = dist.runtimes
base = dist.base


def dump(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    dist.write(path, value)


@pytest.fixture
def model(monkeypatch, tmp_path):
    monkeypatch.setattr(rt, "probe", lambda root, data: root / "python/bin/python3.12")
    monkeypatch.setattr(base, "_probe", lambda *args: None)

    def prepare(bundle, digest, data, release, *, interpreter, output=None):
        python = release / "venv/bin/python"
        python.parent.mkdir(parents=True)
        python.symlink_to(interpreter)
        base._copy_regular(bundle / "next_install.py", release / "next_install.py")
        dump(release / "installed.json", {"candidate": data["candidate"], "version": data["version"], "sha256": digest})

    monkeypatch.setattr(base, "_prepare_release", prepare)
    return tmp_path / "installation"


def make_bundle(tmp_path, letter="a", patch=16):
    bundle = tmp_path / ("bundle-" + letter)
    bundle.mkdir()
    data = json.loads((builder.PROJECT / "scripts/locks/runtime-linux-x86_64.json").read_text())
    data["python"] = f"3.12.{patch}"
    data["archive"] = f"cpython-{data['python']}+{data['build']}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
    data["url"] = data["url"].rsplit("/", 1)[0] + "/" + data["archive"].replace("+", "%2B")
    (bundle / "runtime").mkdir()
    archive = bundle / "runtime" / data["archive"]
    with tarfile.open(archive, "w:gz") as stream:
        info = tarfile.TarInfo("python/bin/python3.12")
        payload = f"fixture runtime {patch}".encode()
        info.size, info.mode = len(payload), 0o700
        stream.addfile(info, io.BytesIO(payload))
    data["sha256"] = rt.sha(archive)
    dump(bundle / "runtime.json", data)
    dump(bundle / "target.json", builder.target("x86_64"))
    (bundle / "wheels").mkdir()
    wheel = bundle / "wheels/cerebro_next-0.4.28-py3-none-any.whl"
    wheel.write_bytes(b"application wheel fixture")
    requirements = bundle / "requirements.txt"
    requirements.write_text(f"cerebro-next==0.4.28 --hash=sha256:{rt.sha(wheel)}\n")
    for name in dist.SCRIPTS:
        shutil.copyfile(builder.PROJECT / "scripts" / name, bundle / name)
    manifest = {"format": 4, "channel": base.CHANNEL, "candidate": "ng-" + letter * 40,
                "source_commit": letter * 40, "distribution": "cerebro-next", "version": "0.4.28",
                "wheel": wheel.name, "wheel_sha256": rt.sha(wheel), "requirements_sha256": rt.sha(requirements),
                "target_sha256": rt.sha(bundle / "target.json"), "runtime_sha256": rt.sha(bundle / "runtime.json")}
    dump(bundle / "candidate.json", manifest)
    return bundle, builder.seal(bundle), manifest, data


def install_fixture(tmp_path, prefix, letter="a", patch=16):
    bundle, digest, manifest, data = make_bundle(tmp_path, letter, patch)
    result = dist.install(bundle, digest, prefix)
    return result, manifest, data


def legacy_workspace(prefix):
    """Model the Alpha 4 receipt and retained managed workspace."""
    receipt = prefix / base.INSTALLATION
    record = json.loads(receipt.read_text())
    del record["workspace"]
    dist.write(receipt, record)
    workspace = prefix / "workspace"
    workspace.mkdir(mode=0o700)
    return workspace


def test_architecture_and_runtime_descriptor_locks():
    for arch in ("x86_64", "aarch64"):
        data = json.loads((builder.PROJECT / f"scripts/locks/runtime-linux-{arch}.json").read_text())
        assert rt.descriptor(data) == data
        assert arch in rt.identity(data) and data["sha256"] in rt.identity(data)


def test_install_upgrade_rollback_and_runtime_retention(tmp_path, model):
    first, one, r1 = install_fixture(tmp_path, model)
    assert first["active"] == one["candidate"] and first["controller_ready"]
    note = legacy_workspace(model) / "user-data"
    note.write_text("preserve Unicode: čćž")
    _, two, r2 = install_fixture(tmp_path, model, "b", 17)
    _, three, r3 = install_fixture(tmp_path, model, "c", 18)
    assert dist.rollback(model, two["candidate"])["active"] == two["candidate"]
    assert dist.garbage_collect(model, apply=True)["removed"] == []
    assert all((model / "runtimes" / rt.identity(r)).is_dir() for r in (r1, r2, r3))
    with pytest.raises(rt.LifecycleError, match="active"):
        dist.remove_release(model, two["candidate"])
    dist.rollback(model, three["candidate"])
    dist.remove_release(model, two["candidate"])
    assert dist.garbage_collect(model)["eligible"] == [rt.identity(r2)]
    assert (model / "runtimes" / rt.identity(r2)).exists()
    assert dist.garbage_collect(model, apply=True)["removed"] == [rt.identity(r2)]
    assert dist.rollback(model, one["candidate"])["active"] == one["candidate"]
    result = dist.uninstall(model)
    assert result["active"] is None and result["installed"] == []
    assert result["controller_retained"]
    assert result["runtime_references"] == [rt.identity(r1)]
    assert note.read_text() == "preserve Unicode: čćž"
    assert dist.uninstall(model)["installed"] == []


def test_failed_upgrade_preserves_active_workspace_and_rollback(tmp_path, model, monkeypatch):
    _, one, r1 = install_fixture(tmp_path, model)
    note = legacy_workspace(model) / "note"
    note.write_text("keep")
    bundle, digest, two, r2 = make_bundle(tmp_path, "b", 17)

    def broken(*args, **kwargs):
        (args[3] / "partial").write_text("failed install")
        raise RuntimeError("offline installation failed")

    monkeypatch.setattr(base, "_prepare_release", broken)
    with pytest.raises(RuntimeError, match="offline"):
        dist.install(bundle, digest, model)
    assert dist.status(model)["active"] == one["candidate"]
    assert not (model / "releases" / two["candidate"]).exists()
    assert note.read_text() == "keep"
    assert dist.garbage_collect(model, apply=True)["removed"] == [rt.identity(r2)]
    assert (model / "runtimes" / rt.identity(r1)).is_dir()


def public_home(tmp_path, monkeypatch, mode):
    home = tmp_path / "home"
    for path, permissions in ((home, 0o750), (home / ".local", mode),
                              (home / ".local/share", mode), (home / ".local/bin", mode)):
        path.mkdir()
        path.chmod(permissions)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{home / '.local/bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".state"))
    return home


@pytest.mark.parametrize("mask", [0o002, 0o022, 0o077])
def test_public_lifecycle_in_verified_directory(tmp_path, model, monkeypatch, mask):
    home = public_home(tmp_path, monkeypatch, 0o755)
    prefix = home / ".local/share/cerebro-next-private"
    first, first_digest, one, _ = make_bundle(tmp_path)
    second, second_digest, two, _ = make_bundle(tmp_path, "b", 17)
    original_umask = os.umask(mask)
    try:
        assert dist.install(first, first_digest, prefix, public=True)["active"] == one["candidate"]
        assert dist.install(second, second_digest, prefix, public=True)["active"] == two["candidate"]
        assert dist.rollback(prefix, one["candidate"])["active"] == one["candidate"]
        assert dist.uninstall(prefix)["installed"] == []
    finally:
        os.umask(original_umask)
    for path in (prefix, prefix / "runtimes", prefix / "control", prefix / "releases",
                 prefix / "bin", prefix / "controllers", prefix / "trash"):
        assert stat.S_IMODE(path.stat().st_mode) == 0o700
    for directory in (home / ".local", home / ".local/share", home / ".local/bin"):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o755
    assert list((home / ".local/bin").iterdir()) == []
    assert not (home / ".config").exists()
    assert not (home / ".state").exists()


@pytest.mark.parametrize("mode", [0o700, 0o750, 0o755, 0o775, 0o777])
def test_public_ancestor_modes(tmp_path, model, monkeypatch, mode):
    home = public_home(tmp_path, monkeypatch, mode)
    prefix = home / ".local/share/cerebro-next-private"
    bundle, digest, _, _ = make_bundle(tmp_path)
    if mode in {0o775, 0o777}:
        with pytest.raises(base.UnsafeAncestor, match="world-writable|group-writable"):
            dist.install(bundle, digest, prefix, public=True)
        assert not prefix.exists()
        assert list((home / ".local/bin").iterdir()) == []
        assert not (home / ".config").exists() and not (home / ".state").exists()
    else:
        assert dist.install(bundle, digest, prefix, public=True)["active"]


def test_public_default_private_lifecycle(tmp_path, model, monkeypatch, capsys):
    home = public_home(tmp_path, monkeypatch, 0o775)
    standard = home / ".local/share/cerebro-next-private"
    private = home / ".cerebro/app"
    monkeypatch.setenv("SHELL", "/bin/bash")
    monkeypatch.setattr(dist.tempfile, "tempdir", str(tmp_path))
    first, first_digest, one, _ = make_bundle(tmp_path)
    second, second_digest, two, _ = make_bundle(tmp_path, "b", 17)

    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["cerebro-manage", *map(str, arguments)])
        mask = os.umask(0o002)
        try:
            result = dist.main()
        finally:
            os.umask(mask)
        return result, capsys.readouterr()

    assert run("install", "--bundle", first, "--sha256", first_digest, "--public",
               "--prefix", standard)[0] == 1
    rc, output = run("install", "--bundle", first, "--sha256", first_digest, "--public", "--human")
    assert rc == 0 and f"Installation directory: {private}" in output.out
    assert "export PATH" not in output.out and "group-writable" in output.out
    assert "Public launchers were not registered:" in output.out
    assert not (home / ".bashrc").exists() and not (home / ".profile").exists()
    assert not list((home / ".local/bin").iterdir())
    assert str(private / "bin/cerebro") in output.out
    assert stat.S_IMODE(private.stat().st_mode) == 0o700
    assert dist.status(private)["active"] == one["candidate"]

    # The original private prefix is reused when launchers become eligible.
    assert run("upgrade", "--bundle", second, "--sha256", second_digest, "--fix-launcher-permissions")[0] == 0
    assert (home / ".local/bin/cerebro").readlink() == private / "bin/cerebro"
    assert dist.status(private)["active"] == two["candidate"]
    assert run("rollback", "--candidate", one["candidate"])[0] == 0
    assert dist.status(private)["active"] == one["candidate"]
    assert run("uninstall")[0] == 0
    assert dist.status(private)["installed"] == []
    assert not standard.exists()
    assert list((home / ".local/bin").iterdir()) == []
    assert not (home / ".config").exists() and not (home / ".state").exists()
    assert all(stat.S_IMODE((home / part).stat().st_mode) == 0o755 for part in (".local", ".local/bin"))
    assert stat.S_IMODE((home / ".local/share").stat().st_mode) == 0o775


@pytest.mark.parametrize("unsafe", ["world-writable", "symlink"])
def test_default_install_does_not_hide_unsafe_paths(tmp_path, model, monkeypatch, capsys, unsafe):
    home = public_home(tmp_path, monkeypatch, 0o755)
    previous = home / ".local/share/cerebro-next-private"
    if unsafe == "world-writable":
        directory = previous.parent
        previous.mkdir(mode=0o700)
        directory.chmod(0o777)
    else:
        directory = home / ".local/bin"
        directory.rmdir()
        directory.symlink_to(tmp_path)
    bundle, digest, _, _ = make_bundle(tmp_path)
    monkeypatch.setattr(sys, "argv", ["cerebro-install", "install", "--bundle", str(bundle),
                                     "--sha256", digest, "--public"])
    message = {"symlink": "symbolic links", "world-writable": unsafe}[unsafe]
    assert dist.main() == 1
    error = json.loads(capsys.readouterr().err)["error"]["message"]
    assert str(directory) in error and message in error
    assert not (home / ".cerebro").exists()
    assert not (home / ".cerebro-next-private").exists()
    if previous.exists():
        assert not list(previous.iterdir())


def test_existing_private_prefix_upgrade_can_keep_unrelated_public_command(tmp_path, model, monkeypatch, capsys):
    home = public_home(tmp_path, monkeypatch, 0o750)
    private = home / ".cerebro-next-private"
    original, digest, _, _ = make_bundle(tmp_path)
    dist.install(original, digest, private)
    command = home / ".local/bin/cerebro"
    command.write_text("unrelated command")
    updated, new_digest, release, _ = make_bundle(tmp_path, "b", 17)
    monkeypatch.setattr(dist.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["cerebro-manage", "upgrade", "--bundle", str(updated), "--sha256",
                                    new_digest, "--public", "--human"])
    mask = os.umask(0o002)
    try:
        assert dist.main() == 0
    finally:
        os.umask(mask)
    output = capsys.readouterr().out
    assert "Public launchers were not registered:" in output and "unrelated public command" in output
    assert command.read_text() == "unrelated command"
    assert dist.status(private)["active"] == release["candidate"]


def test_verified_standard_prefix_is_independent_of_public_bin(tmp_path, monkeypatch):
    home = public_home(tmp_path, monkeypatch, 0o750)
    (home / ".local/bin").chmod(0o775)
    prefix = dist.default_prefix(home)
    assert prefix == home / ".cerebro/app"
    assert "group-writable" in dist.public_directory_issue(home)


def test_activation_uses_private_bin_when_public_command_is_shadowed(tmp_path, monkeypatch,
                                                                    model_system_ancestor_ownership):
    home = public_home(tmp_path, monkeypatch, 0o755)
    private = tmp_path / "prefix/bin"
    public = home / ".local/bin"
    private.mkdir(parents=True)
    for name in ("cerebro", "cerebro-manage"):
        launcher = private / name
        launcher.write_text(f"#!/bin/sh\nprintf '%s\\n' 'synthetic {name}'\n")
        launcher.chmod(0o700)
        (public / name).symlink_to(launcher)
    monkeypatch.setenv("SHELL", "/bin/sh")
    for directory in (public, private):
        monkeypatch.setenv("PATH", str(directory))
        assert dist.launchers_on_path(private) == {"cerebro", "cerebro-manage"}
        resolved = subprocess.run(["cerebro", "--version"], capture_output=True, text=True, check=True)
        assert resolved.stdout == "synthetic cerebro\n"
    monkeypatch.setenv("PATH", f".:{public}")
    assert not dist.launchers_on_path(private)
    assert dist.activation_command(private) == f"export PATH={private}${{PATH:+:$PATH}}"
    (public / "cerebro").unlink()
    (public / "cerebro").symlink_to(private / "cerebro-manage")
    monkeypatch.setenv("PATH", f"{public}:{private}")
    assert dist.launchers_on_path(private) == {"cerebro-manage"}


@pytest.mark.parametrize("case", ["user", "system", "denied", "conflict", "occupied", "partial", "relative"])
def test_offline_path_activation_without_installation(tmp_path, monkeypatch, capsys, case):
    private_bin = tmp_path / "private prefix/bin"
    system_bin = tmp_path / "system-bin"
    occupied = system_bin / "cerebro-manage"
    if case == "occupied":
        system_bin.mkdir()
        occupied.symlink_to("missing")
    monkeypatch.setenv("PATH", ".:/usr/bin:/bin" if case == "relative" else "/usr/bin:/bin")
    monkeypatch.setattr(dist.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(dist, "registration_issue", lambda *args, **kwargs: None)
    monkeypatch.setattr(dist, "install", lambda *args, **kwargs: {"active": "synthetic"})
    monkeypatch.setattr(dist, "trusted_system_bin", lambda path: system_bin if path == Path("/usr/bin") else None)
    monkeypatch.setattr(dist.os, "getuid", lambda: 1000)
    monkeypatch.setattr(dist.os, "geteuid", lambda: 1000)
    available = set(dist.SHORT_NAMES) if case == "user" else set()
    if case == "conflict":
        monkeypatch.setattr(dist, "selected_launchers", lambda: {"cerebro-manage": "/usr/bin/cerebro-manage"})
    else:
        monkeypatch.setattr(dist, "selected_launchers", lambda: {})
    monkeypatch.setattr(dist, "launchers_on_path", lambda path: available)
    sudo_calls = []

    def sudo(argv, *, check):
        sudo_calls.append(argv)
        assert check and argv[:7] == ["/usr/bin/sudo", "-u", "root", "--", "/bin/sh", "-c", dist.PUBLISH_SYSTEM]
        assert argv[8] == str(system_bin)
        assert argv[9:] == [dist.system_launcher(private_bin / name) for name in dist.SHORT_NAMES]
        if case == "denied":
            raise subprocess.CalledProcessError(1, argv)
        available.add("cerebro")
        if case == "system":
            available.add("cerebro-manage")

    monkeypatch.setattr(dist.subprocess, "run", sudo)
    monkeypatch.setattr(sys, "argv", ["dist_install.py", "install", "--bundle", str(tmp_path),
                                     "--prefix", str(private_bin.parent), "--sha256", "synthetic",
                                     "--public", "--activate-path"])
    mask = os.umask(0o077)
    try:
        result = dist.main()
    finally:
        os.umask(mask)
    report = capsys.readouterr()
    assert len(sudo_calls) == (case in {"system", "denied", "partial"})
    if case in {"user", "system"}:
        assert result == 0 and json.loads(report.out)["result"]["cli_activation"] is None
    else:
        assert result != 0 and json.loads(report.err)["error"]["code"] == "cli_activation_failed"
    if case == "occupied":
        assert occupied.readlink() == Path("missing")


def test_system_publication_shell_stops_before_writes_on_bad_destination(tmp_path):
    result = subprocess.run(
        ["/bin/sh", "-c", dist.PUBLISH_SYSTEM, "cerebro-launchers",
         str(tmp_path / "missing"), "synthetic launcher", "synthetic manager"],
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert result.returncode != 0 and "missing" in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_system_wrapper_executes_only_for_matching_identity(tmp_path, monkeypatch):
    target = tmp_path / "private 'command"
    target.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    target.chmod(0o700)
    launcher = tmp_path / "launcher"
    launcher.write_text(dist.system_launcher(target))
    command = ["/bin/sh", str(launcher), "argument with spaces", "*"]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert result.stdout == "argument with spaces\n*\n"
    uid = os.getuid()
    monkeypatch.setattr(dist.os, "getuid", lambda: uid + 1)
    launcher.write_text(dist.system_launcher(target))
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 1 and result.stdout == ""


def test_posix_activation_for_directory_with_path_separator(tmp_path, monkeypatch):
    directory = tmp_path / "private:a b"
    directory.mkdir()
    for name in ("cerebro", "cerebro-manage"):
        launcher = directory / name
        launcher.write_text(f"#!/bin/sh\nprintf '%s\\n' '{name}'\n")
        launcher.chmod(0o700)
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    activation = dist.activation_command(directory)
    result = subprocess.run(["/bin/sh", "-c", f"{activation}\ncerebro && cerebro-manage"],
                            capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ["cerebro", "cerebro-manage"]


@pytest.mark.parametrize("path", [".local/bin", ".local/share"])
def test_clean_install_unsafe_path_has_actionable_error_and_no_state(tmp_path, monkeypatch, capsys, path):
    home = public_home(tmp_path, monkeypatch, 0o755)
    (home / path).chmod(0o777)
    bundle, digest, _, _ = make_bundle(tmp_path)
    prefix = home / ".local/share/cerebro-next-private"
    monkeypatch.setattr(sys, "argv", ["cerebro-manage", "install", "--bundle", str(bundle),
                                    "--sha256", digest, "--prefix", str(prefix), "--public"])
    old_mask = os.umask(0o002)
    try:
        assert dist.main() == 1
    finally:
        os.umask(old_mask)
    error = json.loads(capsys.readouterr().err)["error"]
    assert error["code"] == "unsafe_installation_ancestor"
    assert str(home / path) in error["message"] and "world-writable" in error["message"]
    assert "installation and launcher path with trusted" in error["recovery"]
    assert not prefix.exists() and not list((home / ".local/bin").iterdir())
    assert not (home / ".config").exists() and not (home / ".state").exists()


@pytest.mark.parametrize("unreadable", [False, True])
def test_group_writable_ancestor_with_acl_is_rejected(tmp_path, monkeypatch, unreadable):
    directory = public_home(tmp_path, monkeypatch, 0o775) / ".local"
    if unreadable:
        def no_acl_read(*args, **kwargs):
            raise OSError(errno.EACCES, "fixture")
        monkeypatch.setattr(base.os, "getxattr", no_acl_read)
    else:
        # Linux POSIX access ACL with an additional named user having write access.
        acl = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", tag, bits, identifier) for tag, bits, identifier
            in ((1, 7, 0xffffffff), (2, 7, os.getuid() + 1), (4, 7, 0xffffffff),
                (16, 7, 0xffffffff), (32, 5, 0xffffffff)))
        try:
            os.setxattr(directory, "system.posix_acl_access", acl)
        except OSError as error:
            if error.errno == errno.ENOTSUP:
                pytest.skip("test filesystem does not support POSIX access ACLs")
            raise
    with pytest.raises(base.UnsafeAncestor, match="ACL"):
        base._validate_ancestors(directory / "install")


@pytest.mark.parametrize("rejection", ["foreign", "mount", "digest", "access-acl"])
def test_rejected_launcher_repair_preserves_modes(tmp_path, model, monkeypatch, rejection):
    home = public_home(tmp_path, monkeypatch, 0o775)
    prefix = home / ".cerebro-next-private"
    public_bin = home / ".local/bin"
    bundle, digest, _, _ = make_bundle(tmp_path)
    if rejection == "foreign":
        target = public_bin.stat()
        real_fstat = os.fstat

        def foreign(descriptor):
            info = real_fstat(descriptor)
            if (info.st_dev, info.st_ino) == (target.st_dev, target.st_ino):
                fields = list(info)
                fields[4] = os.getuid() + 1
                return os.stat_result(fields)
            return info

        monkeypatch.setattr(dist.os, "fstat", foreign)
    elif rejection == "mount":
        monkeypatch.setattr(dist, "directory_mount", lambda descriptor: os.fstat(descriptor).st_ino)
    elif rejection == "digest":
        digest = "0" * 64
    else:
        real_getxattr = os.getxattr
        inode = public_bin.stat().st_ino

        def inaccessible(path, *args, **kwargs):
            if isinstance(path, int) and os.fstat(path).st_ino == inode:
                raise PermissionError(errno.EACCES, "fixture denied ACL access")
            return real_getxattr(path, *args, **kwargs)

        monkeypatch.setattr(base.os, "getxattr", inaccessible)
    messages = {"foreign": "owner or mode", "mount": "mount boundary", "digest": "SHA-256 mismatch", "access-acl": "ACL"}
    with pytest.raises((base.UnsafeAncestor, rt.LifecycleError), match=messages[rejection]):
        dist.install(bundle, digest, prefix, fix_launchers=True)
    assert not prefix.exists() and not list(public_bin.iterdir())
    assert stat.S_IMODE((home / ".local").stat().st_mode) == stat.S_IMODE(public_bin.stat().st_mode) == 0o775


def test_launcher_repair_does_not_chmod_replaced_child(tmp_path, monkeypatch):
    home = public_home(tmp_path, monkeypatch, 0o775)
    public_bin = home / ".local/bin"
    displaced = home / ".local/bin-displaced"
    local_inode = (home / ".local").stat().st_ino
    real_fchmod = os.fchmod

    def replace_after_parent(descriptor, mode):
        real_fchmod(descriptor, mode)
        if os.fstat(descriptor).st_ino == local_inode:
            public_bin.rename(displaced)
            public_bin.mkdir(mode=0o700)
            public_bin.chmod(0o775)

    monkeypatch.setattr(dist.os, "fchmod", replace_after_parent)
    with pytest.raises(base.UnsafeAncestor, match="changed during permission repair"):
        dist.repair_launcher_permissions(home / ".cerebro-next-private")
    assert stat.S_IMODE(displaced.stat().st_mode) == stat.S_IMODE(public_bin.stat().st_mode) == 0o775


def test_uninstall_leaves_replaced_and_unrelated_public_commands(tmp_path, model, monkeypatch):
    home = public_home(tmp_path, monkeypatch, 0o755)
    bundle, digest, _, _ = make_bundle(tmp_path)
    dist.install(bundle, digest, model, public=True)
    public_bin = home / ".local/bin"
    replaced = public_bin / "cerebro"
    replaced.unlink()
    replaced.write_text("User replacement")
    (public_bin / "other-cli").symlink_to(model / "bin/cerebro")
    result = dist.uninstall(model)
    assert {Path(path).name for path in result["public_launchers_removed"]} == set(dist.PUBLIC_NAMES) - {"cerebro"}
    assert replaced.read_text() == "User replacement"
    assert (public_bin / "other-cli").is_symlink()
    assert (model / "bin/cerebro-manage").exists()
    assert dist.uninstall(model)["public_launchers_removed"] == []


@pytest.mark.parametrize("phase", ["lock", "prepare", "public", "activate"])
def test_handled_fresh_failure_cleans_prefix_and_public_links(tmp_path, model, monkeypatch, phase):
    home = public_home(tmp_path, monkeypatch, 0o755)
    prefix = home / ".local/share/cerebro-next-private"
    bundle, digest, _, _ = make_bundle(tmp_path)
    if phase in {"lock", "activate"}:
        def fail(*args, **kwargs):
            raise OSError("fixture failure")
        name = "_locked" if phase == "lock" else "_activate"
        monkeypatch.setattr(base, name, fail)
    elif phase == "prepare":
        def fail(*args, **kwargs):
            (args[3] / "partial").touch()
            raise OSError("fixture failure")
        monkeypatch.setattr(base, "_prepare_release", fail)
    else:
        symlink = Path.symlink_to

        def fail(path, target, *args, **kwargs):
            if path == home / ".local/bin/cerebro":
                raise OSError("fixture failure")
            symlink(path, target, *args, **kwargs)
        monkeypatch.setattr(Path, "symlink_to", fail)
    with pytest.raises(OSError, match="fixture failure"):
        dist.install(bundle, digest, prefix, public=True)
    assert not prefix.exists()
    assert not list((home / ".local/bin").iterdir())
    assert not (home / ".config").exists() and not (home / ".state").exists()


def test_shared_runtime_is_installed_once(tmp_path, model):
    _, one, r1 = install_fixture(tmp_path, model)
    bundle, digest, two, _ = make_bundle(tmp_path, "b", 16)
    # Reuse the identical pinned archive rather than gzip header timing in test fixtures.
    original = tmp_path / "bundle-a"
    shutil.copyfile(original / "runtime" / r1["archive"], bundle / "runtime" / r1["archive"])
    dump(bundle / "runtime.json", r1)
    two["runtime_sha256"] = rt.sha(bundle / "runtime.json")
    dump(bundle / "candidate.json", two)
    dist.install(bundle, builder.seal(bundle), model)
    assert len(list((model / "runtimes").iterdir())) == 1
    assert len(dist.status(model)["installed"]) == 2
    dist.rollback(model, one["candidate"])


def test_recover_interrupted_release_runtime_staging_and_snapshot(tmp_path, model):
    _, one, r1 = install_fixture(tmp_path, model)
    release = model / "releases" / ("ng-" + "b" * 40)
    release.mkdir(mode=0o700)
    dump(release / dist.REFERENCE, r1)
    dump(release / dist.TRANSACTION, {"format": 1, "candidate": release.name, "runtime": rt.identity(r1)})
    (release / "partial").touch()
    stage = model / "runtimes/.staging-interrupted"
    stage.mkdir(mode=0o700)
    dump(stage / ".dist-stage.json", {"format": 1, "runtime": r1})
    snapshot = model / ".dist-bundle-interrupted"
    snapshot.mkdir(mode=0o700)
    dump(snapshot / ".dist-stage.json", {"format": 1, "prefix": str(model), "kind": "bundle"})
    recovered = dist.recover(model)["recovered"]
    assert set(recovered) == {release.name, stage.name, snapshot.name}
    assert dist.status(model)["active"] == one["candidate"]
    assert dist.recover(model) == {"recovered": []}


def test_recover_partial_controller_link(tmp_path, model):
    install_fixture(tmp_path, model)
    (model / "control/python").unlink()
    assert not dist.status(model)["controller_ready"]
    assert "repaired-controller-link" in dist.recover(model)["recovered"]
    assert dist.status(model)["controller_ready"]


def test_recover_interrupted_deletion(tmp_path, model, monkeypatch):
    install_fixture(tmp_path, model)
    _, two, _ = install_fixture(tmp_path, model, "b", 17)
    dist.rollback(model, "ng-" + "a" * 40)
    real_rmtree = dist.shutil.rmtree

    def interrupted(path, *args, **kwargs):
        if Path(path).parent == model / "trash":
            raise OSError("simulated interrupted deletion")
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(dist.shutil, "rmtree", interrupted)
    with pytest.raises(OSError, match="interrupted"):
        dist.remove_release(model, two["candidate"])
    assert not (model / "releases" / two["candidate"]).exists()
    monkeypatch.setattr(dist.shutil, "rmtree", real_rmtree)
    assert "releases/" + two["candidate"] in dist.recover(model)["recovered"]
    assert list((model / "trash").iterdir()) == []


def test_runtime_corruption_is_not_repaired_over_referenced_data(tmp_path, model):
    _, one, data = install_fixture(tmp_path, model)
    root = model / "runtimes" / rt.identity(data)
    (root / "python/bin/python3.12").write_bytes(b"corrupted")
    with pytest.raises(rt.LifecycleError, match="integrity"):
        dist.rollback(model, one["candidate"])
    assert dist.status(model)["active"] == one["candidate"]
    assert (root / "python/bin/python3.12").read_bytes() == b"corrupted"


def test_busy_runtime_blocks_release_removal_and_cleanup(tmp_path, model):
    _, one, _ = install_fixture(tmp_path, model)
    _, two, data = install_fixture(tmp_path, model, "b", 17)
    dist.rollback(model, one["candidate"])
    root = model / "runtimes" / rt.identity(data)
    with dist.lease(root, application=True):
        with pytest.raises(rt.LifecycleError, match="running"):
            dist.remove_release(model, two["candidate"])
    dist.remove_release(model, two["candidate"])
    with dist.lease(root):
        with pytest.raises(rt.LifecycleError, match="running"):
            dist.garbage_collect(model, apply=True)
    assert dist.garbage_collect(model, apply=True)["removed"] == [root.name]


def test_no_system_python_minor_requirement_for_bootstrap(tmp_path, model, monkeypatch):
    bundle, digest, data, _ = make_bundle(tmp_path)
    monkeypatch.setattr(sys, "version_info", (3, 11, 2))
    assert dist.install(bundle, digest, model)["active"] == data["candidate"]


def test_wrong_architecture_rejected_before_prefix_creation(tmp_path, model, monkeypatch):
    bundle, digest, _, _ = make_bundle(tmp_path)
    monkeypatch.setattr(dist.platform, "machine", lambda: "aarch64")
    with pytest.raises(rt.LifecycleError, match="Requires Linux"):
        dist.install(bundle, digest, model)
    assert not model.exists()


@pytest.mark.parametrize("name,link", [("../escape", None), ("python/../../escape", None),
                                        ("python/link", "/etc"), ("python/link", "../../escape")])
def test_runtime_archive_escape_rejected(tmp_path, name, link):
    archive = tmp_path / "unsafe.tar.gz"
    with tarfile.open(archive, "w:gz") as stream:
        info = tarfile.TarInfo(name)
        if link:
            info.type, info.linkname = tarfile.SYMTYPE, link
        stream.addfile(info)
    with pytest.raises(rt.LifecycleError):
        rt.extract(archive, tmp_path)


def test_unknown_state_and_deletion_journal_fail_closed(tmp_path, model):
    install_fixture(tmp_path, model)
    note = legacy_workspace(model) / "note"
    note.write_text("keep")
    dump(model / "trash" / (uuid4().hex + ".json"), {"format": 1, "path": "../workspace"})
    with pytest.raises(rt.LifecycleError, match="journal"):
        dist.recover(model)
    assert note.read_text() == "keep"


def test_legacy_entrypoint_cannot_bypass_private_runtime_gate(tmp_path):
    bundle, digest, _, _ = make_bundle(tmp_path)
    prefix = tmp_path / "installation"
    with pytest.raises(ValueError, match="dist_install.py"):
        base.install(bundle, digest, prefix)
    assert not prefix.exists()


def test_integrity_failure_prevents_prefix_writes(tmp_path, model):
    bundle, digest, _, _ = make_bundle(tmp_path)
    (bundle / "runtime.json").write_text("{}")
    with pytest.raises(rt.LifecycleError, match="corrupted"):
        dist.install(bundle, digest, model)
    assert not model.exists()


def test_controller_rotation_allows_old_runtime_cleanup(tmp_path, model):
    _, one, r1 = install_fixture(tmp_path, model)
    _, _, r2 = install_fixture(tmp_path, model, "b", 17)
    assert dist.controller_reference(model)[1] == r2
    dist.remove_release(model, one["candidate"])
    root = model / "runtimes" / rt.identity(r1)
    # A manager still executing the prior controller runtime protects it until exit.
    with dist.lease(root):
        with pytest.raises(rt.LifecycleError, match="running"):
            dist.garbage_collect(model, apply=True)
    assert dist.garbage_collect(model, apply=True)["removed"] == [rt.identity(r1)]
    assert dist.controller_reference(model)[0].exists()


def test_failed_activation_can_retry_without_reinstalling(tmp_path, model, monkeypatch):
    _, one, _ = install_fixture(tmp_path, model)
    bundle, digest, two, _ = make_bundle(tmp_path, "b", 17)
    activate = base._activate
    monkeypatch.setattr(base, "_activate", lambda *args: (_ for _ in ()).throw(OSError("activation interrupted")))
    with pytest.raises(OSError, match="interrupted"):
        dist.install(bundle, digest, model)
    assert dist.status(model)["active"] == one["candidate"]
    monkeypatch.setattr(base, "_activate", activate)
    assert dist.install(bundle, digest, model)["active"] == two["candidate"]


def test_failed_runtime_probe_never_publishes_or_changes_active(tmp_path, model, monkeypatch):
    _, one, r1 = install_fixture(tmp_path, model)
    bundle, digest, _, r2 = make_bundle(tmp_path, "b", 17)
    monkeypatch.setattr(rt, "probe", lambda *args: (_ for _ in ()).throw(RuntimeError("runtime probe failed")))
    with pytest.raises(RuntimeError, match="runtime probe failed"):
        dist.install(bundle, digest, model)
    assert dist.status(model)["active"] == one["candidate"]
    assert not (model / "runtimes" / rt.identity(r2)).exists()
    assert (model / "runtimes" / rt.identity(r1)).exists()
    assert not list((model / "runtimes").glob(".staging-*"))


def test_unrelated_existing_prefix_is_preserved(tmp_path, model):
    bundle, digest, _, _ = make_bundle(tmp_path)
    model.mkdir(mode=0o700)
    sentinel = model / "user-data"
    sentinel.write_text("keep")
    with pytest.raises(OSError):
        dist.install(bundle, digest, model)
    assert list(model.iterdir()) == [sentinel] and sentinel.read_text() == "keep"


def test_cli_argument_errors_are_structured():
    import subprocess
    import sys
    result = subprocess.run([sys.executable, "-I", "-B", dist.__file__, "install"], capture_output=True, text=True)
    assert result.returncode == 1
    error = json.loads(result.stderr)
    assert not error["ok"] and error["error"]["code"] == "invalid_arguments"
    assert error["error"]["recovery"]


def test_prefix_conflict_reports_prefix_marker_reason_and_recovery(tmp_path):
    ancestor = tmp_path / "workspace"
    ancestor.mkdir(mode=0o700)
    marker = ancestor / ".cerebro"
    marker.mkdir(mode=0o700)
    requested = ancestor / "new-prefix"
    with pytest.raises(rt.LifecycleError) as caught:
        dist.initialize(requested)
    assert caught.value.code == "prefix_conflict"
    assert str(requested) in str(caught.value) and str(marker) in str(caught.value)
    assert "nesting" in str(caught.value) and "separate dedicated prefix" in caught.value.recovery
    assert marker.is_dir() and not requested.exists()


def test_public_prefix_conflict_reports_both_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    prefix = tmp_path / ".local/bin/install"
    with pytest.raises(rt.LifecycleError) as caught:
        dist.public_plan(prefix)
    assert caught.value.code == "prefix_conflict"
    assert str(prefix) in str(caught.value) and str(tmp_path / ".local/bin/cerebro-next") in str(caught.value)
    assert "dedicated prefix" in caught.value.recovery and not prefix.exists()


def test_bundle_prefix_conflict_reports_both_paths(tmp_path, monkeypatch):
    bundle, digest, _, _ = make_bundle(tmp_path)
    monkeypatch.setattr(dist, "host", lambda data: None)
    prefix = bundle / "installation"
    with pytest.raises(rt.LifecycleError) as caught:
        dist.install(bundle, digest, prefix)
    assert caught.value.code == "prefix_conflict"
    assert str(prefix) in str(caught.value) and str(bundle) in str(caught.value)
    assert "sealed bundle" in caught.value.recovery
    assert not prefix.exists() and (bundle / "SHA256SUMS").is_file()


def test_rebrand_upgrade_preserves_receipt_and_legacy_launchers(tmp_path, model, monkeypatch):
    from cerebro.integrations.mcp_bindings import installation_identity

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / ".local/bin"))
    _, previous, _ = install_fixture(tmp_path, model)
    note = legacy_workspace(model) / "note"
    identity = installation_identity(model)
    for name in ("cerebro", "cerebro-manage"):
        (model / "bin" / name).unlink()
    note.write_text("preserve")
    bundle, digest, _, _ = make_bundle(tmp_path, "b")

    public = tmp_path / ".local/bin"
    public.parent.mkdir(mode=0o700)
    public.mkdir(mode=0o700)
    conflict = public / "cerebro"
    conflict.write_text("#!/bin/sh\nexit 0\n")
    conflict.chmod(0o700)
    with pytest.raises(rt.LifecycleError, match="unrelated public command"):
        dist.install(bundle, digest, model, public=True, replace_public=True, yes=True)
    assert conflict.read_text() == "#!/bin/sh\nexit 0\n"
    assert dist.status(model)["active"] == previous["candidate"]
    conflict.unlink()

    dist.install(bundle, digest, model, public=True)
    for name, legacy in (("cerebro", "cerebro-next"), ("cerebro-manage", "cerebro-next-manage")):
        assert (public / name).resolve(strict=True) == (model / "bin" / legacy)
        assert (public / legacy).resolve(strict=True) == (model / "bin" / legacy)
    assert installation_identity(model) == identity
    assert dist.rollback(model)["active"] == previous["candidate"]
    assert dist.uninstall(model)["active"] is None
    assert note.read_text() == "preserve" and installation_identity(model) == identity


def test_recovery_dispatch_without_managed_workspace(tmp_path, model, monkeypatch):
    install_fixture(tmp_path, model)
    legacy_workspace(model).rename(tmp_path / "workspace-away")
    executed = []
    monkeypatch.setattr(dist.os, "execve", lambda executable, argv, env: executed.append(argv))
    args = ["--json", "recovery", "catalog"]
    dist.launch(model, args)
    assert executed[0][-len(args):] == args
    dist.launch(model, ["notes", "list"])
    assert executed[-1][-2:] == ["notes", "list"]
    with pytest.raises(FileNotFoundError):
        dist.launch(model, ["native-tools"])


@pytest.mark.parametrize("mode", ["quiet", "verbose", "failure"])
def test_human_dependency_diagnostics(monkeypatch, tmp_path, capsys, mode):
    def install(*args, output, **kwargs):
        output.write(b"Fixture dependency diagnostic\n")
        if mode == "failure":
            raise ValueError("Fixture dependency failure")
        return {"active": "ng-example"}

    argv = ["cerebro-manage", "install", "--bundle", str(tmp_path), "--sha256", "0" * 64, "--human"]
    if mode == "verbose":
        argv.append("--verbose")
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(dist, "install", install)
    monkeypatch.setattr(dist.tempfile, "tempdir", str(tmp_path))
    assert dist.main() == (1 if mode == "failure" else 0)
    captured = capsys.readouterr()
    assert ("Fixture dependency diagnostic" in captured.err) == (mode == "verbose")
    logs = list(tmp_path.glob("cerebro-dependencies-*.log"))
    if mode == "failure":
        log, = logs
        assert str(log) in captured.err
        assert log.stat().st_mode & 0o777 == 0o600
        assert log.read_text() == "Fixture dependency diagnostic\n"
    else:
        assert logs == []


def test_fresh_dist_install_has_no_managed_workspace(tmp_path, model, monkeypatch):
    home = public_home(tmp_path, monkeypatch, 0o775)
    prefix = dist.default_prefix(home)
    assert prefix == home / ".cerebro/app"
    original, first, _ = install_fixture(tmp_path, prefix)
    assert original["workspace"] is None and not (prefix / "workspace").exists()
    assert stat.S_IMODE(prefix.parent.stat().st_mode) == 0o700
    assert not (prefix.parent / "workspaces.json").exists()
    assert not (prefix.parent / "recovery").exists()
    install_fixture(tmp_path, prefix, "b", 17)
    assert dist.rollback(prefix)["active"] == first["candidate"]
    assert not (prefix / "workspace").exists()


def test_private_resources_can_precede_installation(tmp_path, model, monkeypatch):
    home = public_home(tmp_path, monkeypatch, 0o755)
    private = home / ".cerebro"
    private.mkdir(mode=0o700)
    recovery = private / "recovery"
    recovery.mkdir(mode=0o700)
    retained = recovery / "retained"
    retained.write_text("synthetic")
    prefix = private / "app"
    assert install_fixture(tmp_path, prefix)[0]["active"]
    assert retained.read_text() == "synthetic"
    assert not (prefix / "workspace").exists()


def test_dist_preserves_both_legacy_default_prefixes_or_refuses_ambiguity(tmp_path):
    for name in ("standard", "fallback"):
        home = tmp_path / name
        standard = home / ".local/share/cerebro-next-private"
        fallback = home / ".cerebro-next-private"
        original = standard if name == "standard" else fallback
        original.mkdir(parents=True, mode=0o700)
        assert dist.default_prefix(home) == original
        current = home / ".cerebro/app"
        current.mkdir(mode=0o700, parents=True)
        with pytest.raises(rt.LifecycleError, match="installation locations"):
            dist.default_prefix(home)


@pytest.mark.parametrize("case", ["active", "missing", "unsafe", "occupied", "legacy_link", "shadowed", "manager_shadowed"])
def test_installer_reports_command_availability(tmp_path, model, monkeypatch, capsys,
                                                model_system_ancestor_ownership, case):
    mode = 0o775 if case == "unsafe" else 0o755
    home = public_home(tmp_path, monkeypatch, mode)
    public = home / ".local/bin"
    prefix = home / ".cerebro/app" if case == "unsafe" else home / "private prefix"
    other_bin = tmp_path / "other-bin"
    other_bin.mkdir(mode=0o700)
    path = str(other_bin) if case == "missing" else os.pathsep.join(map(str, (other_bin, public)))
    monkeypatch.setenv("PATH", path)
    unrelated = None
    if case in {"occupied", "shadowed", "manager_shadowed"}:
        unrelated = {"occupied": public / "cerebro", "shadowed": other_bin / "cerebro",
                     "manager_shadowed": other_bin / "cerebro-manage"}[case]
        unrelated.write_bytes(b"unrelated command")
        unrelated.chmod(0o700)
    if case == "legacy_link":
        (public / "cerebro-next").symlink_to(other_bin / "earlier-launcher")
    bundle, digest, _, _ = make_bundle(tmp_path)
    args = ["cerebro-install", "install", "--public", "--bundle", str(bundle), "--sha256", digest]
    if case != "unsafe":
        args.extend(["--prefix", str(prefix)])
    mask = os.umask(0o077)
    try:
        monkeypatch.setattr(sys, "argv", args)
        assert dist.main() == 0
        result = json.loads(capsys.readouterr().out)["result"]
        monkeypatch.setattr(sys, "argv", [*args, "--human"])
        assert dist.main() == 0
    finally:
        os.umask(mask)
    output = capsys.readouterr().out
    cli = prefix / "bin/cerebro"
    active = case in {"active", "manager_shadowed"}
    assert result["cerebro_on_path"] is active and result["private_launcher"] == str(cli)
    assert (result["cli_activation"] is None) == (case == "active")
    if active:
        assert "Use cerebro --version" in output and Path(shutil.which("cerebro")) == public / "cerebro"
        assert (public / "cerebro").samefile(cli)
    else:
        assert "short command 'cerebro' is not active" in output
        assert f"Run {shlex.quote(str(cli))} --version" in output
        assert cli.is_file() and os.access(cli, os.X_OK)
    if case == "manager_shadowed":
        assert f"Manage with {shlex.quote(str(prefix / 'bin/cerebro-manage'))} status" in output
    if unrelated is not None:
        assert unrelated.read_bytes() == b"unrelated command" and not unrelated.is_symlink()
    if case == "legacy_link":
        assert (public / "cerebro-next").readlink() == other_bin / "earlier-launcher"
        assert not os.path.lexists(public / "cerebro")
    assert "export PATH" not in output and "activation is required" not in output
    assert stat.S_IMODE(public.stat().st_mode) == mode and os.environ["PATH"] == path
    assert not (home / ".profile").exists() and not (home / ".bashrc").exists()


def test_existing_install_validates_private_home_mode(tmp_path, model, monkeypatch):
    home = public_home(tmp_path, monkeypatch, 0o755)
    private = home / ".cerebro"
    prefix = private / "app"
    install_fixture(tmp_path, prefix)
    private.chmod(0o755)
    with pytest.raises(ValueError, match=str(private)):
        dist.status(prefix)
    assert stat.S_IMODE(private.stat().st_mode) == 0o755


@pytest.mark.parametrize("machine,arch", [("aarch64", "aarch64"), ("arm64", "aarch64"), ("x86_64", "x86_64")])
def test_linux_installer_matches_architecture_aliases(monkeypatch, machine, arch):
    monkeypatch.setattr(dist.platform, "machine", lambda: machine)
    dist.host(builder.target(arch))
    wrong = "x86_64" if arch == "aarch64" else "aarch64"
    with pytest.raises(rt.LifecycleError, match="Requires Linux"):
        dist.host(builder.target(wrong))
