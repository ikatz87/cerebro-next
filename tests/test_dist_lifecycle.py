"""Focused modeled lifecycle, corruption, reference retention and crash-recovery tests."""

import errno
import io
import json
import os
from pathlib import Path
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


def test_architecture_and_runtime_descriptor_locks():
    for arch in ("x86_64", "aarch64"):
        data = json.loads((builder.PROJECT / f"scripts/locks/runtime-linux-{arch}.json").read_text())
        assert rt.descriptor(data) == data
        assert arch in rt.identity(data) and data["sha256"] in rt.identity(data)


def test_install_upgrade_rollback_and_runtime_retention(tmp_path, model):
    first, one, r1 = install_fixture(tmp_path, model)
    assert first["active"] == one["candidate"] and first["controller_ready"]
    note = model / "workspace/user-data"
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
    note = model / "workspace/note"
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


@pytest.fixture
def private_group(tmp_path, monkeypatch):
    config = tmp_path / "nss"
    config.mkdir()
    (config / "nsswitch.conf").write_text("passwd: files\ngroup: files\n")
    gid = (tmp_path.stat().st_gid or 1000)
    (config / "passwd").write_text(f"owner:x:{os.getuid()}:{gid}::/:/bin/sh\n")
    (config / "group").write_text(f"private:x:{gid}:\n")
    (config / "gshadow").write_text("private:!::\n")
    monkeypatch.setattr(base, "_ACCOUNT_CONFIG", config)
    monkeypatch.setattr(base, "_PAM_GROUP_POLICY", config / "vendor-group.conf")
    if tmp_path.stat().st_gid == 0:
        ancestor_stat = base._ancestor_stat

        def modeled_group(path):
            info = ancestor_stat(path)
            if not path.is_relative_to(tmp_path):
                return info
            from types import SimpleNamespace
            return SimpleNamespace(st_uid=info.st_uid, st_mode=info.st_mode, st_gid=gid)

        monkeypatch.setattr(base, "_ancestor_stat", modeled_group)
    return config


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
def test_public_lifecycle_in_user_private_group(tmp_path, model, monkeypatch, private_group, mask):
    home = public_home(tmp_path, monkeypatch, 0o775)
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
                 prefix / "bin", prefix / "workspace", prefix / "controllers", prefix / "trash"):
        assert stat.S_IMODE(path.stat().st_mode) == 0o700
    for directory in (home / ".local", home / ".local/share", home / ".local/bin"):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o775
    assert (home / ".local/bin/cerebro").readlink() == prefix / "bin/cerebro"
    assert not (home / ".config").exists()
    assert not (home / ".state").exists()


@pytest.mark.parametrize("mode", [0o700, 0o750, 0o755, 0o775, 0o777])
@pytest.mark.parametrize("shared", [False, True])
def test_public_ancestor_modes(tmp_path, model, monkeypatch, private_group, mode, shared):
    home = public_home(tmp_path, monkeypatch, mode)
    prefix = home / ".local/share/cerebro-next-private"
    if shared:
        group = private_group / "group"
        group.write_text(group.read_text().strip() + "another-user\n")
    bundle, digest, _, _ = make_bundle(tmp_path)
    if mode == 0o777 or (shared and mode == 0o775):
        with pytest.raises(base.UnsafeAncestor, match="world-writable|supplementary member"):
            dist.install(bundle, digest, prefix, public=True)
        assert not prefix.exists()
        assert list((home / ".local/bin").iterdir()) == []
        assert not (home / ".config").exists() and not (home / ".state").exists()
    else:
        assert dist.install(bundle, digest, prefix, public=True)["active"]


def test_public_default_fallback_lifecycle(tmp_path, model, monkeypatch, private_group, capsys):
    home = public_home(tmp_path, monkeypatch, 0o775)
    standard = home / ".local/share/cerebro-next-private"
    private = home / ".cerebro-next-private"
    shadow = private_group / "gshadow"
    shadow.unlink()
    shadow.mkdir()  # The process cannot read the group credentials.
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
    assert f"export PATH={private / 'bin'}${{PATH:+:$PATH}}" in output.out
    assert "Private installation selected:" in output.out and "gshadow" in output.out
    assert "Public launchers were not registered:" in output.out
    assert not (home / ".bashrc").exists() and not (home / ".profile").exists()
    assert not list((home / ".local/bin").iterdir())
    assert str(private / "bin/cerebro") in output.out
    assert stat.S_IMODE(private.stat().st_mode) == 0o700
    assert dist.status(private)["active"] == one["candidate"]

    # The original private installation is reused even if its account records
    # can now be verified and the standard installation location is available.
    shadow.rmdir()
    shadow.write_text("private:!::\n")
    assert run("upgrade", "--bundle", second, "--sha256", second_digest, "--public")[0] == 0
    assert dist.status(private)["active"] == two["candidate"]
    assert run("rollback", "--candidate", one["candidate"])[0] == 0
    assert dist.status(private)["active"] == one["candidate"]
    assert run("uninstall")[0] == 0
    assert dist.status(private)["installed"] == []
    assert not standard.exists()
    assert (home / ".local/bin/cerebro").readlink() == private / "bin/cerebro"
    assert not (home / ".config").exists() and not (home / ".state").exists()
    assert all(stat.S_IMODE((home / part).stat().st_mode) == 0o775
               for part in (".local", ".local/bin", ".local/share"))


@pytest.mark.parametrize("unsafe", ["world-writable", "shared", "symlink"])
def test_default_fallback_does_not_hide_unsafe_paths(tmp_path, monkeypatch, private_group, unsafe):
    home = public_home(tmp_path, monkeypatch, 0o775)
    (private_group / "gshadow").unlink()
    if unsafe == "world-writable":
        (home / ".local/share").chmod(0o777)
    elif unsafe == "shared":
        group = private_group / "group"
        group.write_text(group.read_text().strip() + "other\n")
    else:
        (home / ".local/bin").rmdir()
        (home / ".local/bin").symlink_to(tmp_path)
    message = {"shared": "supplementary member", "symlink": "symbolic links", "world-writable": unsafe}[unsafe]
    with pytest.raises(ValueError, match=message):
        if unsafe == "symlink":
            dist.public_directory_issue(home)
        else:
            dist.default_prefix(home, installing=True)
    assert not (home / ".cerebro-next-private").exists()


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


def test_verified_standard_prefix_is_independent_of_public_bin(tmp_path, monkeypatch, private_group):
    home = public_home(tmp_path, monkeypatch, 0o750)
    (home / ".local/bin").chmod(0o775)
    (private_group / "gshadow").unlink()
    monkeypatch.setattr(Path, "read_text", _deny_shadow_read(Path.read_text, private_group))
    prefix, reason = dist.default_prefix(home, installing=True)
    assert prefix == home / ".local/share/cerebro-next-private" and reason is None
    assert f"permission denied reading {private_group / 'gshadow'}" in dist.public_directory_issue(home)


def _deny_shadow_read(read_text, account_config):
    def read(path, *args, **kwargs):
        if path == account_config / "gshadow":
            raise PermissionError(errno.EACCES, "fixture")
        return read_text(path, *args, **kwargs)
    return read


def test_activation_uses_private_bin_when_public_command_is_shadowed(tmp_path, monkeypatch):
    private = tmp_path / "prefix/bin"
    registered = tmp_path / "public/bin"
    for directory in (private, registered):
        directory.mkdir(parents=True)
        for name in ("cerebro", "cerebro-manage"):
            launcher = directory / name
            launcher.write_text("#!/bin/sh\n")
            launcher.chmod(0o700)
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("PATH", str(registered))
    assert dist.cli_activation(private, registered) is None
    monkeypatch.setenv("PATH", f".:{registered}")
    assert dist.cli_activation(private, registered) == f"export PATH={private}${{PATH:+:$PATH}}"


def test_posix_activation_for_directory_with_path_separator(tmp_path, monkeypatch):
    directory = tmp_path / "private:a b"
    directory.mkdir()
    for name in ("cerebro", "cerebro-manage"):
        launcher = directory / name
        launcher.write_text(f"#!/bin/sh\nprintf '%s\\n' '{name}'\n")
        launcher.chmod(0o700)
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    activation = dist.cli_activation(directory, directory)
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
    assert "trusted installation and launcher path" in error["recovery"]
    assert not prefix.exists() and not list((home / ".local/bin").iterdir())
    assert not (home / ".config").exists() and not (home / ".state").exists()


@pytest.mark.parametrize("scenario", ["primary", "alias", "identity-provider", "initgroups", "gshadow-provider", "pam", "password"])
def test_ambiguous_or_shared_group_is_rejected(tmp_path, monkeypatch, private_group, scenario):
    home = public_home(tmp_path, monkeypatch, 0o775)
    directory = home / ".local"
    gid = base._ancestor_stat(directory).st_gid
    passwd = private_group / "passwd"
    group = private_group / "group"
    nss = private_group / "nsswitch.conf"
    if scenario == "primary":
        passwd.write_text(passwd.read_text() + f"other:x:{os.getuid() + 1}:{gid}::/:/bin/sh\n")
    elif scenario == "alias":
        group.write_text(group.read_text() + f"alias:x:{gid}:other\n")
    elif scenario == "identity-provider":
        nss.write_text(nss.read_text().replace("group: files", "group: files sss"))
    elif scenario == "initgroups":
        nss.write_text(nss.read_text() + "initgroups: files ldap\n")
    elif scenario == "gshadow-provider":
        nss.write_text(nss.read_text() + "gshadow: sss files\n")
    elif scenario == "pam":
        (private_group / "security").mkdir()
        (private_group / "security/group.conf").write_text("*;*;*;Al0000-2400;private\n")
    else:
        group.write_text(group.read_text().replace(":x:", ":password:", 1))
    with pytest.raises(base.UnsafeAncestor, match="group"):
        base._validate_ancestors(directory / "install")


@pytest.mark.parametrize("record", ["private:!::other", "private:!:other:", "private:hash::", None])
def test_shadow_group_can_invalidate_public_membership(tmp_path, monkeypatch, private_group, record):
    home = public_home(tmp_path, monkeypatch, 0o775)
    shadow = private_group / "gshadow"
    if record is None:
        shadow.unlink()
        shadow.mkdir()  # Model an unreadable shadow database, even when run as root.
    else:
        shadow.write_text(record + "\n")
    with pytest.raises(base.UnsafeAncestor, match="gshadow"):
        base._validate_ancestors(home / ".local/install")


@pytest.mark.parametrize("source", ["stock", "custom-record", "unreadable"])
def test_systemd_local_identity_provider(tmp_path, monkeypatch, private_group, source):
    home = public_home(tmp_path, monkeypatch, 0o775)
    nss = private_group / "nsswitch.conf"
    nss.write_text(nss.read_text().replace("files", "files systemd"))
    userdb = tmp_path / "userdb"
    monkeypatch.setattr(base, "_USERDB_SERVICES", tmp_path / "sockets")
    monkeypatch.setattr(base, "_USERDB_RECORDS", (userdb,))
    if source == "stock":
        base._validate_ancestors(home / ".local/install")
        return
    if source == "custom-record":
        userdb.mkdir()
        (userdb / "other.user").touch()
    else:
        userdb.write_text("not a readable record directory")
    with pytest.raises(base.UnsafeAncestor, match="group"):
        base._validate_ancestors(home / ".local/install")


@pytest.mark.parametrize("unreadable", [False, True])
def test_group_writable_ancestor_with_acl_is_rejected(tmp_path, monkeypatch, private_group, unreadable):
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
    with pytest.raises(base.UnsafeAncestor, match="access ACL"):
        base._validate_ancestors(directory / "install")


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
    note = model / "workspace/note"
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
    identity = installation_identity(model)
    for name in ("cerebro", "cerebro-manage"):
        (model / "bin" / name).unlink()
    note = model / "workspace/note"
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
    (model / "workspace").rename(tmp_path / "workspace-away")
    executed = []
    monkeypatch.setattr(dist.os, "execve", lambda executable, argv, env: executed.append(argv))
    args = ["--json", "recovery", "catalog"]
    dist.launch(model, args)
    assert executed[0][-len(args):] == args
    with pytest.raises(FileNotFoundError):
        dist.launch(model, ["notes", "list"])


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
