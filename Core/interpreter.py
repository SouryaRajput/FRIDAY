import os
import sys
import tempfile
import subprocess
from typing import Dict, Any

class PythonInterpreter:
    """
    Executes dynamically generated Python code in an isolated subprocess.
    Allows FRIDAY to solve complex mathematical, data processing, or file manipulation tasks
    without requiring pre-coded tools.
    """
    def __init__(self, workspace_dir: str = "."):
        self.workspace_dir = os.path.abspath(workspace_dir)

    def execute(self, code: str) -> Dict[str, Any]:
        """
        Executes the provided Python code and returns the stdout, stderr, and success status.
        """
        print("\n[Interpreter] 🧠 Executing dynamic Python code...")
        
        # We write the code to a temporary file
        fd, script_path = tempfile.mkstemp(suffix=".py", text=True)
        try:
            with os.fdopen(fd, 'w') as f:
                f.write(code)
            
            # Execute the script in a subprocess
            result = subprocess.run(
                [sys.executable, script_path],
                cwd=self.workspace_dir,
                capture_output=True,
                text=True,
                timeout=30 # Prevent infinite loops
            )
            
            output = result.stdout.strip()
            error = result.stderr.strip()
            
            if result.returncode == 0:
                print(f"[Interpreter] ✅ Execution successful.")
                return {
                    "success": True,
                    "output": output if output else "Code executed successfully with no output.",
                    "error": ""
                }
            else:
                print(f"[Interpreter] ❌ Execution failed.")
                return {
                    "success": False,
                    "output": output,
                    "error": error
                }
                
        except subprocess.TimeoutExpired:
            print("[Interpreter] ⏳ Execution timed out.")
            return {
                "success": False,
                "output": "",
                "error": "Execution timed out after 30 seconds."
            }
        except Exception as e:
            print(f"[Interpreter] ❌ Interpreter error: {e}")
            return {
                "success": False,
                "output": "",
                "error": str(e)
            }
        finally:
            # Clean up the temporary file
            if os.path.exists(script_path):
                os.remove(script_path)

# Singleton instance
interpreter = PythonInterpreter()
