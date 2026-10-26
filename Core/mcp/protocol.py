"""
Model Context Protocol (MCP) JSON-RPC 2.0 message models.
"""

from dataclasses import dataclass, field
from typing import Optional, Dict, Any, Union


@dataclass
class MCPMessage:
    jsonrpc: str = "2.0"


@dataclass
class MCPRequest(MCPMessage):
    method: str = ""
    params: Dict[str, Any] = field(default_factory=dict)
    id: Optional[Union[str, int]] = None

    def to_dict(self) -> Dict[str, Any]:
        d = {
            "jsonrpc": self.jsonrpc,
            "method": self.method,
            "params": self.params,
        }
        if self.id is not None:
            d["id"] = self.id
        return d


@dataclass
class MCPResponse(MCPMessage):
    id: Optional[Union[str, int]] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[Dict[str, Any]] = None

    @property
    def is_error(self) -> bool:
        return self.error is not None

