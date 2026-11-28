"""Bounded terminal selection shared by interactive installation screens."""

from collections import deque
from contextlib import contextmanager
import os
import re
import shutil
import sys
import termios
import tty
import unicodedata

import click


def _line(text, width):
    """Keep labels on one physical row, including wide Unicode characters."""
    result = []
    used = 0
    for char in text:
        if unicodedata.category(char).startswith("C"):
            char = " "
        size = 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
        if used + size > width:
            break
        result.append(char)
        used += size
    return "".join(result)


@contextmanager
def _terminal_input():
    """Hold raw mode for the whole screen, avoiding per-key input flushes."""
    try:
        fd = sys.stdin.fileno()
    except (OSError, ValueError):
        fd = -1
    if fd < 0 or not os.isatty(fd):
        yield click.getchar
        return
    previous = termios.tcgetattr(fd)
    try:
        tty.setraw(fd, termios.TCSANOW)
        yield lambda: os.read(fd, 32).decode("utf-8", errors="replace")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, previous)


def choose(title, options, *, multi=False, defaults=()):
    """Use a bounded alternate screen; always return terminal ownership to Click."""
    if not options:
        return [] if multi else None
    selected = set(defaults)
    cursor = 0
    pending = deque()
    fragment = ""

    def write(value):
        click.echo(value, nl=False, err=True, color=True)

    with _terminal_input() as getchar:
        try:
            write("\x1b[?1049h\x1b[?25l\x1b[2J\x1b[H")
            width, height = shutil.get_terminal_size()
            width = max(1, width - 1)
            rows = max(1, height - 3)
            write(_line(title, width) + "\r\n")
            write(_line("↑/↓ navigate · Space select · Enter confirm · q cancel", width))
            while True:
                start = max(0, cursor - rows + 1)
                for row, (label, value) in enumerate(options[start:start + rows], 3):
                    index = start + row - 3
                    marker = "▶" if index == cursor else " "
                    check = ("[x]" if value in selected else "[ ]") if multi else " "
                    write(f"\x1b[{row};1H\x1b[2K" + _line(f"{marker} {check} {label}", width))
                if not pending:
                    chunk = getchar()
                    if not chunk:
                        raise EOFError()
                    chunk = fragment + chunk
                    incomplete = re.search(r"\x1b(?:\[|O)?$", chunk)
                    fragment = incomplete.group() if incomplete else ""
                    complete = chunk[:incomplete.start()] if incomplete else chunk
                    pending.extend(re.findall(r"\x1b\[[AB]|\x1bO[AB]|[^\x1b]", complete))
                if not pending:
                    continue
                key = pending.popleft()
                if key in {"\x1b[A", "\x1bOA", "k"}:
                    cursor = (cursor - 1) % len(options)
                elif key in {"\x1b[B", "\x1bOB", "j"}:
                    cursor = (cursor + 1) % len(options)
                elif key == " " and multi:
                    value = options[cursor][1]
                    if value in selected:
                        selected.remove(value)
                    else:
                        selected.add(value)
                elif key in {"\r", "\n"}:
                    return sorted(selected) if multi else options[cursor][1]
                elif key in {"q", "\x03", "\x04"}:
                    raise click.exceptions.Exit(1)
        finally:
            write("\x1b[?25h\x1b[?1049l")
