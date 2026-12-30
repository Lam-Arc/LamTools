"""Normal composer model records bound to one standalone realtime session."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..llm import LLMClientProtocol

OPENCODE_GO_URL = "https://opencode.ai/inference/go/v1"
OPENCODE_REALTIME_OUTPUT_TOKENS = 4096

@dataclass(frozen=True)
class RealtimeSelectedModel:
    record_id: str
    model: str
    label: str
    external: bool
    client: LLMClientProtocol = field(repr=False)
    # A bounded output budget for realtime controls, independent of model selection.
    max_output_tokens: int = 1024
