"""
ActionVani – Form-Field Reasoning Submodule.

Stages:
  Stage A: Field Identity Resolution (identity.py)
  Stage B: Deterministic Field Mapping (mapping.py)
  Stage C: LLM-Based Form-Field Reasoning (stage_c.py, llm_client.py)
  Full Pipeline: process_form_fields (process.py)
  Deterministic Mock: process_form_fields (mock.py)
"""

from backend.ai.reasoning.identity import (
    ResolvedFieldIdentity,
    SemanticIdentity,
    resolve_field_identities,
)
from backend.ai.reasoning.llm_client import OllamaClient
from backend.ai.reasoning.mapping import map_resolved_fields
from backend.ai.reasoning.process import process_form_fields
from backend.ai.reasoning.stage_c import StageCEngine

__all__ = [
    "OllamaClient",
    "ResolvedFieldIdentity",
    "SemanticIdentity",
    "StageCEngine",
    "map_resolved_fields",
    "process_form_fields",
    "resolve_field_identities",
]
