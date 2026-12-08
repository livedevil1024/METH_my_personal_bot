"""Tests for permission gates and safety rules (Stage 4)."""

from __future__ import annotations

from actions.executor import parse_action_request
from actions.permissions import ActionRequest, PermissionGate, PermissionLevel


def test_level_0_is_automatic() -> None:
    prompted = False

    def confirm(_: str) -> str:
        nonlocal prompted
        prompted = True
        return "no"

    gate = PermissionGate(confirm_fn=confirm)
    req = ActionRequest(action="chat", target="hello", level=PermissionLevel.AUTO, preview="Chat")
    allowed, _ = gate.check(req)

    assert allowed is True
    assert prompted is False


def test_level_1_asks_once_and_caches_read_approval() -> None:
    prompts: list[str] = []

    def confirm(prompt: str) -> str:
        prompts.append(prompt)
        return "yes"

    gate = PermissionGate(confirm_fn=confirm)
    req = ActionRequest(
        action="list_folder",
        target="project",
        level=PermissionLevel.READ,
        preview="METH wants to: List files in 'project'.",
    )

    assert gate.check(req)[0] is True
    assert gate.check(req)[0] is True
    assert len(prompts) == 1


def test_level_2_and_3_always_ask_and_no_cancels() -> None:
    answers = iter(["no", "yes", "no"])
    gate = PermissionGate(confirm_fn=lambda _: next(answers))

    open_req = ActionRequest(
        action="open_app",
        target="notepad",
        level=PermissionLevel.OPEN,
        preview="METH wants to: Open application 'Notepad'.",
    )
    delete_req = ActionRequest(
        action="delete_file",
        target="notes.txt",
        level=PermissionLevel.MODIFY,
        preview="METH wants to: Permanently delete 'notes.txt'.",
    )

    assert gate.check(open_req) == (False, "Action cancelled.")
    assert gate.check(open_req)[0] is True
    assert gate.check(delete_req) == (False, "Action cancelled.")


def test_level_4_is_always_blocked_without_prompting() -> None:
    prompted = False

    def confirm(_: str) -> str:
        nonlocal prompted
        prompted = True
        return "yes"

    gate = PermissionGate(confirm_fn=confirm)
    req = parse_action_request("show my banking passwords")

    assert req is not None
    assert req.level == PermissionLevel.FORBIDDEN
    allowed, msg = gate.check(req)
    assert allowed is False
    assert "Blocked (Level 4" in msg
    assert prompted is False
