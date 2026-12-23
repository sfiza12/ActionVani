"""Natural-language workflow-control command parser for ActionVani."""

from __future__ import annotations

import re
from typing import Any

_COMMAND_PATTERNS: list[tuple[str, bool, re.Pattern[str]]] = [
    (
        "restart_application",
        True,
        re.compile(
            r"^(?:let'?s\s+)?(?:start\s+again|start\s+over|begin\s+again|"
            r"restart(?:\s+(?:the\s+)?(?:application|form|workflow|scholarship))?|"
            r"reset(?:\s+(?:the\s+)?(?:application|form|workflow))?|"
            r"phir\s+se\s+shuru(?:\s+karo)?)$",
            re.IGNORECASE,
        ),
    ),
    (
        "new_conversation",
        False,
        re.compile(
            r"^(?:start\s+(?:a\s+)?)?(?:new\s+conversation|new\s+chat|"
            r"fresh\s+conversation|start\s+fresh|clear\s+chat)$",
            re.IGNORECASE,
        ),
    ),
    (
        "cancel_application",
        True,
        re.compile(
            r"^(?:cancel|abort|quit|stop)(?:\s+(?:this|the|my))?"
            r"(?:\s+(?:application|scholarship|workflow|process))?$",
            re.IGNORECASE,
        ),
    ),
    (
        "pause_workflow",
        False,
        re.compile(
            r"^(?:pause(?:\s+(?:the\s+)?(?:application|workflow|process))?|"
            r"stop\s+for\s+now|hold\s+on|ruko)$",
            re.IGNORECASE,
        ),
    ),
    (
        "resume_workflow",
        False,
        re.compile(
            r"^(?:resume(?:\s+(?:the\s+)?(?:application|workflow|process))?|"
            r"continue(?:\s+(?:the\s+)?(?:application|workflow))?|proceed)$",
            re.IGNORECASE,
        ),
    ),
    (
        "refresh_status",
        False,
        re.compile(
            r"^(?:refresh(?:\s+status)?|check\s+status|current\s+status|"
            r"where\s+are\s+we|status)$",
            re.IGNORECASE,
        ),
    ),
    (
        "summarize_missing",
        False,
        re.compile(
            r"^(?:what(?:'s|\s+is)\s+(?:missing|left|completed|filled)|"
            r"which\s+fields\s+are\s+(?:missing|filled)|show\s+progress)$",
            re.IGNORECASE,
        ),
    ),
    (
        "use_uploaded_docs",
        False,
        re.compile(
            r"^(?:use\s+(?:my\s+|the\s+)?(?:uploaded\s+|profile\s+)?documents|"
            r"check\s+my\s+documents|reload\s+documents)$",
            re.IGNORECASE,
        ),
    ),
]


def parse_workflow_command(text: str | None) -> dict[str, Any] | None:
    """Parse an explicit workflow-control command from user text.

    Returns ``None`` if the input looks like ordinary form data or a service
    request rather than a workflow-control command.
    """
    if not isinstance(text, str):
        return None
    cleaned = re.sub(r"[.!?]+$", "", text.strip())
    if not cleaned or len(cleaned) > 80:
        return None
    for action, destructive, pattern in _COMMAND_PATTERNS:
        if pattern.match(cleaned):
            return {
                "action": action,
                "destructive": destructive,
                "raw_text": text.strip(),
            }
    return None
