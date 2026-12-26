"""Terminal fixtures for isolated source CLI tests. Never drive an installed launcher."""

from contextlib import contextmanager
import os
import pty
import select
import signal
import subprocess
import sys
import termios
from unittest.mock import patch

from cerebro.core import cli_decisions

QUESTION = "Type yes to confirm or press Enter to cancel: "
ENTRY = "import sys; from cerebro.next_cli import main; main(None, sys.argv[1:])"


@contextmanager
def local_terminal(answer=None):
    """CliRunner replaces stdin. Simulate only the terminal boundary in adapter tests."""
    with patch.object(cli_decisions, "_terminal", return_value=0), patch.object(cli_decisions, "_ask") as ask:
        if answer is None:
            ask.side_effect = AssertionError("Unexpected question")
        else:
            ask.return_value = answer == "yes"
        yield ask
        assert ask.call_count <= 1


def terminal_run(root, *args, answer=None, during=None, entry=ENTRY, env=None):
    """Keep stdout, stderr and a narrow real PTY separate. No input for direct commands."""
    command = [sys.executable, "-c", entry, *args]
    master, slave = pty.openpty()
    prompt = b""
    try:
        termios.tcsetwinsize(slave, (24, 32))
        with subprocess.Popen(command, cwd=root, env={**(os.environ if env is None else env), "NO_COLOR": "1"},
                              stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
            try:
                if answer is not None:
                    while not prompt.endswith(QUESTION.encode()):
                        ready, _, _ = select.select([master, child.stdout, child.stderr], [], [], 90)
                        assert master in ready, ("Missing live question", prompt, child.poll())
                        prompt += os.read(master, 8192)
                    assert prompt.count(QUESTION.encode()) == 1
                    assert b"Response:" not in prompt and b"\x1b" not in prompt
                    if during:
                        during()
                    if answer == "INTERRUPT":
                        child.send_signal(signal.SIGINT)
                    else:
                        os.write(master, b"\x04" if answer == "EOF" else (answer + "\n").encode())
                else:
                    assert during is None
                out, err = child.communicate(timeout=180)
                while select.select([master], [], [], 0)[0]:
                    extra = os.read(master, 8192)
                    assert answer is not None and QUESTION.encode() not in extra, extra
            finally:
                if child.poll() is None:
                    child.kill()
        return subprocess.CompletedProcess(command, child.returncode, out, err), prompt.decode()
    finally:
        os.close(master)
        os.close(slave)


def ordinary_definition(root, args, during=None):
    """Inject races just after the CLI decision, before issuing a scoped host approval."""
    if during is None:
        return terminal_run(root, "definitions", *args, "--json")[0]
    from typer.testing import CliRunner
    from cerebro.core import definition_cli_actions as actions
    from cerebro.core.main_router import app

    original = actions._review

    def review(*params):
        assert original(*params)
        during()
        return True

    with local_terminal(), patch.object(actions, "_review", review):
        result = CliRunner().invoke(app, ["-d", str(root), "definitions", *args, "--json"])
    return subprocess.CompletedProcess(args, result.exit_code, result.stdout, result.stderr)
