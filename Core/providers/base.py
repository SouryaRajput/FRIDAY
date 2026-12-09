"""
Base provider abstraction and data models.
"""

from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any
from abc import ABC, abstractmethod


@dataclass
class ProviderResponse:
    content: str
    model: str
    provider: str
    usage: Dict[str, Any] = field(default_factory=dict)
    raw_response: Optional[Any] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None


class BaseProvider(ABC):
    def __init__(self, name: str, default_model: str = ""):
        self.name = name
        self.default_model = default_model

    @abstractmethod
    def complete(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        tools: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        *, timeout: Optional[float] = None, max_output_tokens: Optional[int] = None,
    ) -> ProviderResponse:
        """Execute chat completion synchronously."""
        pass

