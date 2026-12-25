"""Contextual dialogue-state management for ActionVani."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class DialogueState:
    session_id: str
    user_id: str | None = None
    workflow_name: str = "scholarship"
    current_section: str | None = None
    pending_field: str | None = None
    pending_question_id: str | None = None
    expected_answer_type: str | None = None
    pending_question_snapshot: dict[str, Any] | None = None
    previous_answers: dict[str, Any] = field(default_factory=dict)
    confirmed_corrections: dict[str, Any] = field(default_factory=dict)
    unresolved_fields: list[str] = field(default_factory=list)
    last_browser_action: str | None = None
    browser_state: str | None = None
    recent_turns: list[dict[str, str]] = field(default_factory=list)
    processed_answers: dict[str, str] = field(default_factory=dict)

    def add_turn(self, role: str, text: str) -> None:
        clean = (text or "").strip()
        if not clean:
            return
        self.recent_turns.append({"role": role, "text": clean[:300]})
        if len(self.recent_turns) > 10:
            self.recent_turns = self.recent_turns[-10:]

    def update_from_section_result(self, result: dict[str, Any]) -> None:
        if result.get("section_title"):
            self.current_section = str(result["section_title"])
        if result.get("workflow_state"):
            self.browser_state = str(result["workflow_state"])
        pq = result.get("pending_question")
        if isinstance(pq, dict):
            self.pending_field = pq.get("field_key")
            self.pending_question_id = pq.get("question_id")
            self.expected_answer_type = pq.get("type")
            self.pending_question_snapshot = dict(pq)
        elif result.get("workflow_state") not in {"VALIDATION_ERROR", "CLARIFICATION_REQUIRED", "PAUSED"}:
            self.pending_field = None
            self.pending_question_id = None
            self.expected_answer_type = None
            self.pending_question_snapshot = None
        missing = result.get("missing_fields")
        if isinstance(missing, list):
            self.unresolved_fields = [str(m) for m in missing]

    def reset(self) -> None:
        self.current_section = None
        self.pending_field = None
        self.pending_question_id = None
        self.expected_answer_type = None
        self.pending_question_snapshot = None
        self.previous_answers.clear()
        self.confirmed_corrections.clear()
        self.unresolved_fields.clear()
        self.last_browser_action = None
        self.browser_state = "IDLE"
        self.recent_turns.clear()
        self.processed_answers.clear()


class DialogueStateManager:
    def __init__(self) -> None:
        self._states: dict[str, DialogueState] = {}

    def get_or_create(self, session_id: str, user_id: str | None = None) -> DialogueState:
        st = self._states.get(session_id)
        if st is None:
            st = DialogueState(session_id=session_id, user_id=user_id)
            self._states[session_id] = st
        elif user_id and not st.user_id:
            st.user_id = user_id
        return st

    def reset(self, session_id: str) -> None:
        if session_id in self._states:
            self._states[session_id].reset()


dialogue_state_manager = DialogueStateManager()
