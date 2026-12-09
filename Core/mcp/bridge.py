"""
MCPBridge — Client bridge connecting ORION to external VS Code coding agents
via Model Context Protocol JSON-RPC and structured task handoff specifications.
"""

import os
import json
import uuid
from typing import Dict, Any, Optional, List, Union
from .protocol import MCPRequest, MCPResponse


class MCPBridge:
    def __init__(self):
        self._request_counter = 0

    def format_request(self, method: str, params: Dict[str, Any], req_id: Optional[Union[str, int]] = None) -> Dict[str, Any]:
        """Format a JSON-RPC 2.0 MCP request payload."""
        if req_id is None:
            self._request_counter += 1
            req_id = f"mcp-{self._request_counter}"
        
        request = MCPRequest(method=method, params=params, id=req_id)
        return request.to_dict()

    def parse_response(self, raw_data: Union[str, bytes, dict]) -> MCPResponse:
        """Parse raw JSON-RPC response text into an MCPResponse object."""
        if isinstance(raw_data, (str, bytes)):
            data = json.loads(raw_data)
        else:
            data = raw_data

        return MCPResponse(
            jsonrpc=data.get("jsonrpc", "2.0"),
            id=data.get("id"),
            result=data.get("result"),
            error=data.get("error")
        )

    def generate_task_spec_markdown(
        self,
        task_id: str,
        goal: str,
        acceptance_criteria: str,
        target_files: Optional[List[str]] = None,
        constraints: Optional[List[str]] = None
    ) -> str:
        """
        Generate a standardized markdown specification file for VS Code coding agents
        (e.g. Cline, Roo Code, Copilot, Claude Code).
        """
        files_section = ""
        if target_files:
            files_section = "\n### Targeted In-Scope Files:\n" + "\n".join(f"- `{f}`" for f in target_files)

        constraints_section = ""
        if constraints:
            constraints_section = "\n### Execution Constraints:\n" + "\n".join(f"- {c}" for c in constraints)

        return f"""# FRIDAY TASK SPECIFICATION: {task_id}

> **Directive for Coding Agent:** This is an automated task delegation from FRIDAY V3 Project Manager.
> Implement the required modifications, ensure all linter and build tests pass, and report completion.

## Objective
{goal}

## Acceptance Criteria
{acceptance_criteria}
{files_section}
{constraints_section}

## Handoff Contract
1. Perform file modifications strictly within workspace boundaries.
2. Run project tests (`npm test` / `pytest`) to verify 0 regressions.
3. When ready for verification, notify FRIDAY or commit changes.
"""

    def write_task_spec_to_workspace(
        self,
        workspace_path: str,
        task_id: str,
        goal: str,
        acceptance_criteria: str,
        target_files: Optional[List[str]] = None
    ) -> str:
        """Write task specification to .orion/task_spec.md in target project workspace."""
        orion_dir = os.path.join(workspace_path, ".orion")
        os.makedirs(orion_dir, exist_ok=True)
        spec_path = os.path.join(orion_dir, "task_spec.md")
        content = self.generate_task_spec_markdown(
            task_id=task_id,
            goal=goal,
            acceptance_criteria=acceptance_criteria,
            target_files=target_files
        )
        with open(spec_path, "w") as f:
            f.write(content)
        return spec_path


default_mcp_bridge = MCPBridge()

