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
            r"start\s+from\s+scratch|start\s+fresh(?:\s+application)?|"
            r"new\s+application|fresh\s+application|"
            r"restart(?:\s+(?:the\s+)?(?:application|form|workflow|scholarship))?|"
            r"reset(?:\s+(?:the\s+)?(?:application|form|workflow))?|"
            r"phir\s+se\s+shuru(?:\s+karo)?|"
            r"(?:आवेदन\s+)?(?:फिर\s+से|दोबारा)\s+शुरू\s*(?:करें|करो)?|"
            r"(?:ಅರ್ಜಿಯನ್ನು\s+)?(?:ಮತ್ತೆ|ಹೊಸದಾಗಿ)\s+(?:ಪ್ರಾರಂಭಿಸಿ|ಶುರು\s+ಮಾಡಿ))$",
            re.IGNORECASE,
        ),
    ),
    (
        "new_conversation",
        False,
        re.compile(
            r"^(?:start\s+(?:a\s+)?)?(?:new\s+conversation|new\s+chat|"
            r"fresh\s+conversation|start\s+fresh|clear\s+chat|"
            r"नई\s+बातचीत\s*(?:शुरू\s+करें)?|ನಯಾ\s*ಚಾಟ್|ಹೊಸ\s+ಸಂಭಾಷಣೆ\s*(?:ಪ್ರಾರಂಭಿಸಿ)?)$",
            re.IGNORECASE,
        ),
    ),
    (
        "cancel_application",
        True,
        re.compile(
            r"^(?:cancel|abort|quit|stop)(?:\s+(?:this|the|my))?"
            r"(?:\s+(?:application|scholarship|workflow|process))?$|"
            r"^(?:आवेदन\s+)?रद्द\s*(?:करें|करो)?$|"
            r"^(?:ಅರ್ಜಿಯನ್ನು\s+)?ರದ್ದು(?:ಗೊಳಿಸಿ|ಮಾಡಿ)?$",
            re.IGNORECASE,
        ),
    ),
    (
        "pause_workflow",
        False,
        re.compile(
            r"^(?:pause(?:\s+(?:the\s+)?(?:application|workflow|process))?|"
            r"stop\s+for\s+now|hold\s+on|ruko|"
            r"(?:आवेदन\s+)?(?:रोकें|रोको|विराम\s+दें)|"
            r"(?:ಅರ್ಜಿಯನ್ನು\s+)?(?:ನಿಲ್ಲಿಸಿ|ವಿರಾಮಗೊಳಿಸಿ))$",
            re.IGNORECASE,
        ),
    ),
    (
        "resume_workflow",
        False,
        re.compile(
            r"^(?:(?:please\s+)?(?:resume|continue)(?:\s+(?:from\s+where\s+(?:you|we)\s+(?:stopped|left\s+off)|where\s+we\s+left\s+off|(?:with\s+)?(?:the\s+)?(?:existing\s+)?(?:application|workflow|process|form|draft)))?|"
            r"proceed(?:\s+(?:with\s+)?(?:the\s+)?(?:application|workflow|form))?|"
            r"keep\s+going|go\s+ahead|move\s+forward|next\s+step|"
            r"(?:आवेदन\s+)?(?:जारी\s+रखें|आगे\s+बढ़ें|फिर\s+से\s+जारी\s+करें)|"
            r"(?:ಅರ್ಜಿಯನ್ನು\s+)?(?:ಮುಂದುವರಿಸಿ|ಮುಂದುವರಿಸು))$",
            re.IGNORECASE,
        ),
    ),
    (
        "refresh_status",
        False,
        re.compile(
            r"^(?:refresh(?:\s+status)?|check\s+status|current\s+status|"
            r"where\s+are\s+we|status|"
            r"(?:आवेदन\s+की\s+)?स्थिति\s*(?:जांचें|बताएं|ताज़ा\s+करें)?|"
            r"(?:ಅರ್ಜಿಯ\s+)?ಸ್ಥಿತಿ(?:ಯನ್ನು)?\s*(?:ಪರಿಶೀಲಿಸಿ|ತಿಳಿಸಿ)?)$",
            re.IGNORECASE,
        ),
    ),
    (
        "summarize_missing",
        False,
        re.compile(
            r"^(?:what(?:'s|\s+is|\s+information\s+is|\s+details\s+are)\s+(?:missing|left|completed|filled)|"
            r"which\s+fields\s+are\s+(?:missing|filled)|show\s+progress|"
            r"कौन[\-\s]?सी\s+जानकारी\s+(?:बाकी|कम)\s+है|क्या\s+बाकी\s+है|"
            r"ಯಾವ\s+ಮಾಹಿತಿ\s+(?:ಬಾಕಿ|ಕಾಣೆಯಾಗಿದೆ)(?:\s+ಇದೆ)?|ಏನು\s+ಬಾಕಿ\s+ಇದೆ)$",
            re.IGNORECASE,
        ),
    ),
    (
        "use_uploaded_docs",
        False,
        re.compile(
            r"^(?:(?:please\s+)?(?:use|check|get|take|fetch|pull|read|load|apply)\s+"
            r"(?:the\s+)?(?:information|info|data|details|values?)?\s*(?:from\s+)?"
            r"(?:my\s+|the\s+)?(?:uploaded\s+|profile\s+|saved\s+)?"
            r"(?:documents?|files?|certificates?|marks?\s*cards?|aadhaar|id)"
            r"(?:\s+(?:information|info|data|details|values?|again))?|"
            r"(?:please\s+)?(?:re)?check\s+(?:my\s+|the\s+)?(?:uploaded\s+)?documents(?:\s+again)?|"
            r"reload\s+documents|search\s+my\s+documents|look\s+in\s+my\s+documents|"
            r"(?:it(?:'s|\s+is)\s+in|i\s+already\s+(?:uploaded|provided)\s+(?:that|it)\s+in)\s+"
            r"(?:my\s+|the\s+)?(?:uploaded\s+)?documents?|"
            r"मेरे\s+(?:अपलोड\s+किए\s+गए\s+)?दस्तावेज़\s+(?:उपयोग|इस्तेमाल)\s+करें|"
            r"ನನ್ನ\s+(?:ಅಪ್‌ಲೋಡ್\s+ಮಾಡಿದ\s+)?ದಾಖಲೆಗಳನ್ನು\s+ಬಳಸಿ)$",
            re.IGNORECASE,
        ),
    ),
    (
        "check_manual_banking",
        False,
        re.compile(
            r"^(?:(?:i\s+(?:have\s+)?)?(?:completed|filled|entered|saved|done\s+with)\s+(?:the\s+)?bank(?:ing)?\s+(?:details|info|information|section)(?:\s+manually)?|"
            r"bank(?:ing)?\s+details\s+(?:completed|done|filled)|"
            r"check\s+bank(?:ing)?\s+(?:details|section))$",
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
