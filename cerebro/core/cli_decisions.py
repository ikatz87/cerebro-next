"""Local CLI decisions. Application authorization and commit checks remain independent."""

import os
import sys
import termios

from .access import require_local_owner
from .profiles import ProfileError, require_registration


QUESTION = "Type yes to confirm or press Enter to cancel: "
FLAG_HELP = "Authorize non-interactive use. Does not skip a terminal decision."


class TerminalRequired(ProfileError):
    """A potentially automated caller cannot make a terminal decision."""


def display(value):
    """Keep names and paths on one line and escape terminal control characters."""
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in str(value))


def _terminal():
    try:
        fd = sys.stdin.fileno()
        if not sys.stdin.closed and os.isatty(fd):
            return fd
    except (AttributeError, OSError, ValueError):
        pass
    return None


def _ask(fd, message):
    # Use only the input terminal for the question, even with --json or redirected
    # diagnostics. Never open a controlling terminal on behalf of a pipe or file.
    try:
        output = os.open(os.ttyname(fd), os.O_WRONLY | os.O_NOCTTY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not os.isatty(output) or not os.path.samestat(os.fstat(fd), os.fstat(output)):
                return False
            if not termios.tcgetattr(fd)[3] & termios.ICANON:
                return False
            termios.tcflush(fd, termios.TCIFLUSH)
            prompt = (message + "\n" + QUESTION).encode("utf-8", errors="backslashreplace")
            if os.write(output, prompt) != len(prompt):
                return False
            return os.read(fd, 4096) == b"yes\n"
        finally:
            os.close(output)
    except (EOFError, KeyboardInterrupt, OSError, termios.error, ValueError):
        return False


def changed():
    raise ProfileError("The target or effect changed. Review the current state and retry.", "confirmation_required")


def decide(root, consequence, *, automation=False, identity=None, registration=True, name=None):
    """None means a verified ordinary command. Only existing flags authorize scripts."""
    require_local_owner()
    fd = _terminal()
    if fd is None:
        if automation:
            return True
        raise TerminalRequired(
            "This command requires the owner's local terminal.", "confirmation_required",
            details={"workspace": {"root": str(root)}} if not registration else None,
        )
    if registration:
        profile = require_registration(root)["profile_id"]
        if identity is not None and profile != identity:
            changed()
        identity = profile
    if consequence is not None:
        if not consequence:
            changed()
        target = display(root)
        if name:
            target = f"{display(name)} ({target})"
        if identity:
            target += f" [{display(identity)}]"
        if not _ask(fd, f"Workspace {target}\n{display(consequence)}"):
            return False
    require_local_owner()
    if _terminal() != fd:
        changed()
    if registration:
        from .cli_common import workspace_selectors
        from .workspaces import select

        if (select(*workspace_selectors()) != root
                or require_registration(root)["profile_id"] != identity):
            changed()
    return True


def workspace_evidence(root):
    """Pin effects that span more than one record, including retained memberships."""
    from cerebro.mutation import _fingerprint
    from cerebro.workspace_recovery import RecoveryError

    try:
        return _fingerprint(root)
    except (RecoveryError, OSError) as exc:
        raise ProfileError("Cannot verify the current workspace contents.", "confirmation_required") from exc


def relationship_message(edge):
    def endpoint(side):
        value = edge[side]
        return f"{value['module_key']} {value['entity_type']} {value['entity_uid']}"

    return (f"End {edge['relation_type']} relationship {edge['relationship_uid']} from "
            f"{endpoint('source')} to {endpoint('target')}. Both records remain. The link can be restored.")


def remove_membership(root, left, right, apply):
    """Retained Learning endpoints can be unlinked even when absent from active lists."""
    return reviewed_change(root, lambda: workspace_evidence(root),
                           lambda _: f"Remove the link between {left} and {right}. Both records remain.",
                           lambda _: apply())


def replace_link(root, subject, read, field, destination, apply):
    """Review losing an existing link, including replacement in a larger edit."""
    def inspect():
        record = read()
        target = destination()
        old = record[field]
        loss = old is not None and old != target
        return record, target, workspace_evidence(root) if loss else None

    def describe(state):
        record, target, evidence = state
        if evidence is not None:
            replacement = f" Link it to {target} instead." if target is not None else ""
            return f"Remove the link from {subject} to {record[field]}.{replacement} Both records remain."

    return reviewed_change(root, inspect, describe, lambda _: apply(), direct=True)


def reviewed_change(root, inspect, describe, apply, *, automation=False, direct=False):
    """Bind a decision to live evidence, including changes to a parent's dependents."""
    from cerebro.mutation import mutation_scope

    require_local_owner()
    identity = require_registration(root)["profile_id"]
    before = inspect()
    consequence = describe(before)
    if callable(direct):
        direct = direct(before)
    if (consequence is not None or not direct) and not decide(
        root, consequence, identity=identity, automation=automation,
    ):
        return None
    with mutation_scope(root):
        require_local_owner()
        if require_registration(root)["profile_id"] != identity or before != inspect():
            changed()
        return apply(before)
