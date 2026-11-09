"""Path and cleanup regression tests; all real deletions use owned fixtures."""

import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cerebro.core import uninstall as cleanup


@pytest.fixture
def safe_home(monkeypatch):
    # /tmp is world-writable and is intentionally refused by the production walker.
    with tempfile.TemporaryDirectory(prefix=".qa-user-", dir=Path(__file__).resolve().parents[1]) as directory:
        home = Path(directory)
        # The managed sandbox maps system-owned ancestors to nobody (65534).
        # Model root ownership only for those external ancestors; retain actual
        # ownership and permissions for every directory in the test fixture.
        mapped_ancestors = {
            (info.st_dev, info.st_ino)
            for parent in home.parents
            if (info := parent.stat()).st_uid == 65534
        }
        real_fstat = os.fstat

        def fixture_fstat(fd):
            info = real_fstat(fd)
            if (info.st_dev, info.st_ino) in mapped_ancestors:
                fields = list(info)
                fields[4] = 0
                return os.stat_result(fields)
            return info

        monkeypatch.setattr(cleanup.os, "fstat", fixture_fstat)
        yield home


@pytest.fixture
def identity(safe_home):
    return cleanup.UserIdentity(os.getuid(), "qa-user", safe_home)


@pytest.fixture
def system_plan(monkeypatch, tmp_path):
    """A simulated system installation; path policy is tested separately."""
    plan = cleanup.UninstallPlan(tmp_path / "install", tmp_path / "unit", tmp_path / "wrapper", None, ())
    monkeypatch.setattr(cleanup, "build_plan", lambda **kwargs: plan)
    monkeypatch.setattr(cleanup.os, "geteuid", lambda: 0)
    return plan


@pytest.mark.parametrize("purge,paths", [(True, ()), (False, (Path("/home/test/cerebro"),))])
def test_purge_requires_explicit_path_and_flag(purge, paths):
    with pytest.raises(cleanup.UninstallError):
        cleanup.build_plan(purge=purge, data_dirs=paths)


def test_default_plan_never_resolves_user_or_selects_data(monkeypatch):
    monkeypatch.delenv("CEREBRO_HOME", raising=False)
    monkeypatch.setattr(cleanup, "invoking_user", Mock(side_effect=AssertionError("not needed")))
    monkeypatch.setattr(cleanup, "_validate_target", Mock())
    monkeypatch.setattr(Path, "exists", lambda self: False)
    plan = cleanup.build_plan()
    assert plan.data_dirs == ()
    assert plan.user is None
    assert "Preserve user data outside the installation directory" in plan.actions()
    assert any("Recursively remove installation and everything stored inside:" in action for action in plan.actions())


@pytest.mark.parametrize("path", ["/", "/home", "/opt/other", "relative", "/opt/cerebro/../other"])
def test_untrusted_install_environment_is_rejected(monkeypatch, path):
    monkeypatch.setenv("CEREBRO_HOME", path)
    with pytest.raises(cleanup.UninstallError, match="Custom installation"):
        cleanup.build_plan()


def prepare_data_plan(monkeypatch, identity):
    monkeypatch.delenv("CEREBRO_HOME", raising=False)
    monkeypatch.setattr(cleanup, "invoking_user", lambda: identity)
    # Do not depend on the workstation's actual system paths during plan tests.
    original = cleanup._validate_target
    def validate(path, *, directory, user_uid=None):
        if user_uid is not None:
            original(path, directory=directory, user_uid=user_uid)
    monkeypatch.setattr(cleanup, "_validate_target", validate)
    monkeypatch.setattr(cleanup, "INSTALL_DIR", identity.home / "absent-installation")
    monkeypatch.setattr(cleanup, "WRAPPER_PATH", identity.home / "absent-wrapper")


@pytest.mark.parametrize("selection", ["home", "outside", "parent", "wrong-name", "traversal"])
def test_purge_rejects_non_cerebro_or_outside_home(monkeypatch, identity, selection):
    prepare_data_plan(monkeypatch, identity)
    paths = {
        "home": identity.home,
        "outside": identity.home.parent / "cerebro",
        "parent": identity.home / ".config",
        "wrong-name": identity.home / "important",
        "traversal": identity.home / "x" / ".." / "cerebro",
    }
    with pytest.raises(cleanup.UninstallError):
        cleanup.build_plan(purge=True, data_dirs=(paths[selection],))


def test_purge_accepts_explicit_missing_directory_and_rejects_duplicates(monkeypatch, identity):
    prepare_data_plan(monkeypatch, identity)
    path = identity.home / ".config" / "cerebro"
    assert cleanup.build_plan(purge=True, data_dirs=(path,)).data_dirs == (path,)
    with pytest.raises(cleanup.UninstallError, match="Duplicate"):
        cleanup.build_plan(purge=True, data_dirs=(path, path))


@pytest.mark.parametrize("target_link", [True, False])
def test_symlink_target_and_parent_are_rejected(identity, target_link):
    actual = identity.home / "actual"
    actual.mkdir()
    link = identity.home / "cerebro"
    link.symlink_to(actual, target_is_directory=True)
    path = link if target_link else link / "nested" / "cerebro"
    with pytest.raises(cleanup.UninstallError):
        cleanup._validate_target(path, directory=True, user_uid=identity.uid)
    assert actual.exists()


def test_user_directory_with_foreign_owner_is_rejected(monkeypatch, identity):
    directory = identity.home / "foreign"
    directory.mkdir()
    target = directory / "cerebro"
    target.mkdir()
    foreign = directory.stat()
    real_fstat = os.fstat

    def foreign_fstat(fd):
        info = real_fstat(fd)
        if (info.st_dev, info.st_ino) == (foreign.st_dev, foreign.st_ino):
            fields = list(info)
            fields[4] = identity.uid + 1
            return os.stat_result(fields)
        return info

    monkeypatch.setattr(cleanup.os, "fstat", foreign_fstat)
    with pytest.raises(cleanup.UninstallError, match="Unexpected directory owner"):
        cleanup._validate_target(target, directory=True, user_uid=identity.uid)
    assert target.exists()


def test_world_writable_user_directory_is_rejected(identity):
    directory = identity.home / "shared"
    directory.mkdir()
    directory.chmod(0o777)
    target = directory / "cerebro"
    target.mkdir()
    with pytest.raises(cleanup.UninstallError, match="World-writable directory"):
        cleanup._validate_target(target, directory=True, user_uid=identity.uid)
    assert target.exists()


def test_real_user_removal_unlinks_descendant_symlink_without_following(identity):
    directory = identity.home / "cerebro"
    directory.mkdir()
    outside = identity.home / "keep"
    outside.mkdir()
    (outside / "important").write_text("preserve", encoding="utf-8")
    (directory / "linked").symlink_to(outside, target_is_directory=True)
    (directory / "memory").write_text("selected", encoding="utf-8")
    cleanup._remove(directory, directory=True, user_uid=identity.uid)
    assert not directory.exists()
    assert (outside / "important").read_text() == "preserve"
    cleanup._remove(directory, directory=True, user_uid=identity.uid)


def test_user_identity_uses_passwd_not_home(monkeypatch, identity):
    monkeypatch.setattr(cleanup.os, "getuid", lambda: identity.uid)
    monkeypatch.setattr(cleanup.os, "geteuid", lambda: identity.uid)
    monkeypatch.setenv("HOME", "/untrusted")
    monkeypatch.setattr(cleanup.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_name=identity.name, pw_dir=str(identity.home)))
    assert cleanup.invoking_user() == identity


@pytest.mark.parametrize("sudo_uid,sudo_user", [(None, None), ("0", "root"), ("nonnumeric", "qa"), ("1000", "wrong")])
def test_root_purge_requires_consistent_nonroot_sudo_identity(monkeypatch, sudo_uid, sudo_user):
    monkeypatch.setattr(cleanup.os, "getuid", lambda: 0)
    monkeypatch.setattr(cleanup.os, "geteuid", lambda: 0)
    monkeypatch.delenv("SUDO_UID", raising=False)
    monkeypatch.delenv("SUDO_USER", raising=False)
    if sudo_uid is not None:
        monkeypatch.setenv("SUDO_UID", sudo_uid)
    if sudo_user is not None:
        monkeypatch.setenv("SUDO_USER", sudo_user)
    monkeypatch.setattr(cleanup.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_name="qa", pw_dir="/home/qa"))
    with pytest.raises(cleanup.UninstallError):
        cleanup.invoking_user()


def test_verified_sudo_identity(monkeypatch):
    monkeypatch.setattr(cleanup.os, "getuid", lambda: 0)
    monkeypatch.setattr(cleanup.os, "geteuid", lambda: 0)
    monkeypatch.setenv("SUDO_UID", "1000")
    monkeypatch.setenv("SUDO_USER", "qa")
    monkeypatch.setattr(cleanup.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_name="qa", pw_dir="/home/qa"))
    assert cleanup.invoking_user() == cleanup.UserIdentity(1000, "qa", Path("/home/qa"))


def test_failed_service_stop_does_not_remove_files(monkeypatch, system_plan):
    remove = Mock()
    monkeypatch.setattr(cleanup, "_remove", remove)
    manager = Mock()
    manager.stop_for_removal.return_value = {"status": "error", "message": "stop failed"}
    with pytest.raises(cleanup.UninstallError, match="stop failed"):
        cleanup.execute_plan(system_plan, manager)
    remove.assert_not_called()
    manager.reload.assert_not_called()


def test_reload_failure_preserves_wrapper_install_and_data(monkeypatch, system_plan):
    remove = Mock()
    monkeypatch.setattr(cleanup, "_remove", remove)
    manager = Mock()
    manager.stop_for_removal.return_value = {"status": "success"}
    manager.reload.return_value = {"status": "error", "message": "reload failed"}
    with pytest.raises(cleanup.UninstallError, match="reload failed"):
        cleanup.execute_plan(system_plan, manager)
    assert remove.call_count == 1
    assert remove.call_args.args[0] == system_plan.unit


def test_success_removes_wrapper_last_and_is_repeatable(monkeypatch, system_plan):
    remove = Mock()
    monkeypatch.setattr(cleanup, "_remove", remove)
    manager = Mock()
    manager.stop_for_removal.return_value = {"status": "success"}
    manager.reload.return_value = {"status": "success"}
    for _ in range(2):
        cleanup.execute_plan(system_plan, manager)
    assert [call.args[0] for call in remove.call_args_list] == [system_plan.unit, system_plan.installation, system_plan.wrapper] * 2


def test_unsafe_rmtree_platform_is_rejected_before_path_validation(monkeypatch):
    monkeypatch.setattr(cleanup.shutil.rmtree, "avoids_symlink_attacks", False)
    validate = Mock()
    monkeypatch.setattr(cleanup, "_validate_target", validate)
    with pytest.raises(cleanup.UninstallError, match="safe directory removal"):
        cleanup.build_plan()
    validate.assert_not_called()


def test_changed_plan_blocks_service_calls(monkeypatch, system_plan):
    monkeypatch.setattr(cleanup, "build_plan", lambda **kwargs: None)
    manager = Mock()
    with pytest.raises(cleanup.UninstallError, match="plan changed"):
        cleanup.execute_plan(system_plan, manager)
    assert manager.mock_calls == []


def test_installation_failure_retains_wrapper_and_reports_partial_cleanup(monkeypatch, system_plan):
    remove = Mock(side_effect=[None, cleanup.UninstallError("Permission denied")])
    monkeypatch.setattr(cleanup, "_remove", remove)
    manager = Mock()
    manager.stop_for_removal.return_value = {"status": "success"}
    manager.reload.return_value = {"status": "success"}
    with pytest.raises(cleanup.UninstallError, match="CLI files may already be partially removed"):
        cleanup.execute_plan(system_plan, manager)
    assert [call.args[0] for call in remove.call_args_list] == [system_plan.unit, system_plan.installation]


def test_nonroot_execution_stops_before_service_calls(monkeypatch, system_plan):
    monkeypatch.setattr(cleanup.os, "geteuid", lambda: 1000)
    manager = Mock()
    with pytest.raises(cleanup.UninstallError, match="requires root"):
        cleanup.execute_plan(system_plan, manager)
    assert manager.mock_calls == []
