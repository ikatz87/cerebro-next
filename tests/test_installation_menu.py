"""Exercise the real Click input loop through a controlling pseudo-terminal."""

import errno
import fcntl
import os
from pathlib import Path
import pty
import select
import subprocess
import sys
import termios
import time

import click
import pytest

from cerebro.installation_menu import choose


@pytest.mark.parametrize("ending", [b"q", b"\x03", b"\x04", b"\r"])
def test_installer_repeated_navigation_in_place_and_terminal_restoration(ending):
    master, slave = pty.openpty()
    before = termios.tcgetattr(slave)
    project = Path(__file__).resolve().parents[1]
    script = '''
from tests.legacy_tools_command import tools_command
from cerebro.cli_presentation import OutputMode
from cerebro import tool_manager
from pathlib import Path
tool_manager.discover_profiles = lambda: ["cerebro_next", "personal", "default"]
# The test terminates before any installation or workspace operation.
cli = tools_command(Path("/unused-workspace"), Path("/unused-prefix"), OutputMode())
cli.main(args=["install"])
'''

    def controlling_terminal():
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)

    process = subprocess.Popen([sys.executable, "-c", script], cwd=project,
                               stdin=slave, stdout=slave, stderr=slave,
                               preexec_fn=controlling_terminal)
    output = bytearray()

    def receive_until(predicate):
        deadline = time.monotonic() + 8
        while not predicate(bytes(output)):
            assert time.monotonic() < deadline, bytes(output)
            if select.select([master], [], [], 0.1)[0]:
                try:
                    data = os.read(master, 65536)
                except OSError as exc:
                    if exc.errno == errno.EIO:
                        break
                    raise
                if not data:
                    break
                output.extend(data)
        assert predicate(bytes(output)), bytes(output)

    try:
        receive_until(lambda data: b"\x1b[3;1H" in data)
        for title, next_title in [(b"Select AI integration", b"Select destination type"),
                                  (b"Select destination type", b"Select Hermes profile")]:
            assert output.count(title) == 1
            for key in [b"\x1b[B", b"\x1b[A"] * 12:
                count = output.count(b"\x1b[3;1H")
                os.write(master, key)
                receive_until(lambda data: data.count(b"\x1b[3;1H") > count)
                # Navigation uses absolute row updates, without adding physical lines.
                assert output.count(title) == 1
            os.write(master, b"\r")
            last_label = b"default" if next_title == b"Select Hermes profile" else "Choose another directory…".encode()
            receive_until(lambda data: next_title in data and data.endswith(last_label))
        for key in [b"\x1b[B", b"\x1b[A"] * 12:
            count = output.count(b"\x1b[3;1H")
            os.write(master, key)
            receive_until(lambda data: data.count(b"\x1b[3;1H") > count and data.endswith(b"default"))
            assert output.count(b"Select Hermes profile") == 1
        os.write(master, ending)
        receive_until(lambda data: data.count(b"\x1b[?1049l") == 3)
        process.wait(timeout=8)
        assert output.count(b"Select AI integration") == 1
        assert output.count(b"Select destination type") == 1
        assert output.count(b"Select Hermes profile") == 1
        assert output.count(b"\x1b[?25l") == output.count(b"\x1b[?25h") == 3
        # Every menu adds two header lines only; arrow navigation adds none.
        assert bytes(output).split(b"Select Hermes profile")[0].count(b"\n") == 2
        assert termios.tcgetattr(slave) == before
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        os.close(master)
        os.close(slave)


@pytest.mark.parametrize("error", [OSError("input failed"), KeyboardInterrupt(), EOFError()])
def test_menu_restores_cursor_on_input_exception(monkeypatch, capsys, error):
    def fail():
        raise error
    monkeypatch.setattr(click, "getchar", fail)
    with pytest.raises(type(error)):
        choose("Select groups", [("Notes", "notes")], multi=True)
    assert capsys.readouterr().err.endswith("\x1b[?25h\x1b[?1049l")


def test_batched_navigation_and_multi_selection(monkeypatch, capsys):
    monkeypatch.setattr(click, "getchar", lambda: "\x1b[B \x1b[A \r")
    assert choose("Groups", [("Notes", "notes"), ("Learning", "learning")], multi=True) == ["learning", "notes"]
    output = capsys.readouterr().err
    assert output.count("Groups") == 1
    assert output.count("\n") == 1


@pytest.mark.parametrize("error", [OSError("input failed"), KeyboardInterrupt(), EOFError()])
def test_real_terminal_restored_after_exception(monkeypatch, capsys, error):
    from cerebro import installation_menu
    master, slave = pty.openpty()
    previous = termios.tcgetattr(slave)
    try:
        class Input:
            def fileno(self):
                return slave

        def fail(*args):
            raise error
        monkeypatch.setattr(installation_menu.sys, "stdin", Input())
        monkeypatch.setattr(installation_menu.os, "read", fail)
        with pytest.raises(type(error)):
            choose("Groups", [("Notes", "notes")], multi=True)
        assert termios.tcgetattr(slave) == previous
        assert capsys.readouterr().err.endswith("\x1b[?25h\x1b[?1049l")
    finally:
        os.close(master)
        os.close(slave)


def test_fragmented_arrow_sequence_and_input_eof(monkeypatch):
    chunks = iter(["\x1b", "[", "B", "\r"])
    monkeypatch.setattr(click, "getchar", lambda: next(chunks))
    assert choose("Profiles", [("First", "first"), ("Second", "second")]) == "second"
    monkeypatch.setattr(click, "getchar", lambda: "")
    with pytest.raises(EOFError):
        choose("Profiles", [("First", "first")])
