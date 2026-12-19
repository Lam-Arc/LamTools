"""Normal composer model records bound to one standalone realtime session."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..llm import LLMClientProtocol

@dataclass(frozen=True)
class RealtimeSelectedModel:
    record_id: str
    model: str
    label: str
    external: bool
    client: LLMClientProtocol = field(repr=False)
    # A bounded output budget for realtime controls, independent of model selection.
    max_output_tokens: int = 1024
