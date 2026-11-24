import unittest
import json
from Core.mcp.bridge import MCPBridge
from Core.mcp.protocol import MCPMessage, MCPRequest, MCPResponse

class MCPBridgeTests(unittest.TestCase):
    def test_formats_task_spec_jsonrpc(self):
        bridge = MCPBridge()
        msg = bridge.format_request("task/execute", {"task_id": "123", "goal": "Fix header styling"})
        self.assertEqual(msg["jsonrpc"], "2.0")
        self.assertEqual(msg["method"], "task/execute")
        self.assertEqual(msg["params"]["goal"], "Fix header styling")
        self.assertIn("id", msg)

    def test_parses_jsonrpc_response(self):
        bridge = MCPBridge()
        raw_json = json.dumps({
            "jsonrpc": "2.0",
            "id": "req-1",
            "result": {"status": "completed", "files_modified": ["src/header.tsx"]}
        })
        resp = bridge.parse_response(raw_json)
        self.assertIsInstance(resp, MCPResponse)
        self.assertEqual(resp.id, "req-1")
        self.assertEqual(resp.result["status"], "completed")
        self.assertIn("src/header.tsx", resp.result["files_modified"])

    def test_parses_jsonrpc_error(self):
        bridge = MCPBridge()
        raw_json = json.dumps({
            "jsonrpc": "2.0",
            "id": "req-2",
            "error": {"code": -32603, "message": "Internal error compiling task"}
        })
        resp = bridge.parse_response(raw_json)
        self.assertTrue(resp.is_error)
        self.assertEqual(resp.error["code"], -32603)

    def test_generate_task_specification_file(self):
        bridge = MCPBridge()
        spec_content = bridge.generate_task_spec_markdown(
            task_id="task_onyx_1",
            goal="Align navigation bar items with 24px padding",
            acceptance_criteria="- Navbar links have padding-left: 24px\n- Mobile drawer closes on outside click",
            target_files=["src/components/Navbar.tsx", "src/styles/navbar.css"]
        )
        self.assertIn("# FRIDAY TASK SPECIFICATION: task_onyx_1", spec_content)
        self.assertIn("Align navigation bar items with 24px padding", spec_content)
        self.assertIn("src/components/Navbar.tsx", spec_content)

if __name__ == "__main__":
    unittest.main()

