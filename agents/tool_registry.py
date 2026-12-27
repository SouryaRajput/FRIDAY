import os
import re
import json
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, List, Dict


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict  # {"param_name": "description"}
    function: Callable
    is_safe: bool = True
    category: str = "general"
    tier: int = 1                     # 1 = Core system tool (always present), 2 = Domain skill
    risk_tier: str = "safe"           # safe | notify | approval
    parameters_schema: Optional[dict] = None
    outcome: str = ""
    verification: str = ""
    permission: str = ""

    def __post_init__(self):
        self.permission = self.permission or ("approval" if not self.is_safe else self.risk_tier)
        self.outcome = self.outcome or self.description
        self.verification = self.verification or ("fresh observation" if self.category in {"browser", "interaction"} else "inspect result against requested goal")


class ToolRegistry:
    _tools: dict = {}
    _lock = threading.Lock()

    @classmethod
    def register(cls, tool: Tool):
        with cls._lock:
            cls._tools[tool.name] = tool

    @classmethod
    def get(cls, name: str) -> Optional[Tool]:
        return cls._tools.get(name)

    @classmethod
    def execute(cls, name: str, *, allow_unsafe: bool = False, **kwargs) -> Any:
        tool = cls._tools.get(name)
        if not tool:
            return f"Error: Tool '{name}' not found. Available: {list(cls._tools.keys())}"
        # Critical actions (e.g. sending real-world emails or irreversible destructive actions) require explicit permission
        if (getattr(tool, "risk_tier", "safe") in ("critical", "approval") or not tool.is_safe) and not allow_unsafe:
            return f"Error: Tool '{name}' requires explicit user confirmation."
        try:
            return tool.function(**kwargs)
        except Exception as e:
            return f"Error executing tool '{name}': {str(e)}"

    @classmethod
    def get_tools_for_goal(cls, goal: Optional[str] = None, max_domain_skills: int = 6) -> List[Tool]:
        """
        Two-stage tool retrieval:
        1. Always return all Tier 1 Core tools.
        2. Score and retrieve relevant Tier 2 Domain skills based on goal keyword overlap.
        """
        with cls._lock:
            all_tools = list(cls._tools.values())

        tier1 = [t for t in all_tools if getattr(t, "tier", 1) == 1]
        tier2 = [t for t in all_tools if getattr(t, "tier", 1) > 1]

        if not goal or not tier2:
            return tier1 + tier2[:max_domain_skills]

        # Semantic keyword overlap scoring
        words = set(re.findall(r'\b\w+\b', goal.lower()))
        scored = []
        for t in tier2:
            t_words = set(re.findall(r'\b\w+\b', (t.name + " " + t.description + " " + getattr(t, "category", "")).lower()))
            overlap = len(words & t_words)
            scored.append((overlap, t))

        scored.sort(key=lambda x: x[0], reverse=True)
        selected_tier2 = [t for score, t in scored[:max_domain_skills]]
        return tier1 + selected_tier2

    @classmethod
    def get_openai_tools(cls, tools: Optional[List[Tool]] = None) -> List[dict]:
        """Generate OpenAI-compliant tool calling schema list."""
        target_tools = tools if tools is not None else list(cls._tools.values())
        schema_list = []
        for t in target_tools:
            if t.parameters_schema:
                params_obj = t.parameters_schema
            else:
                properties = {}
                for k, v in t.parameters.items():
                    properties[k] = {"type": "string", "description": v}
                params_obj = {
                    "type": "object",
                    "properties": properties,
                    "required": list(properties.keys())
                }
            schema_list.append({
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": params_obj
                }
            })
        return schema_list

    @classmethod
    def get_tool_descriptions(cls, task_goal: Optional[str] = None) -> str:
        tools = cls.get_tools_for_goal(task_goal) if task_goal else list(cls._tools.values())
        lines = []
        for tool in tools:
            params = ", ".join(f"{k}: {v}" for k, v in tool.parameters.items())
            safety = "" if tool.is_safe else " [REQUIRES CONFIRMATION]"
            tier_badge = " [CORE]" if getattr(tool, "tier", 1) == 1 else " [SKILL]"
            lines.append(f"- {tool.name}({params}){safety}{tier_badge}: {tool.description}")
        return "\n".join(lines)

    @classmethod
    def list_tools(cls) -> list:
        return list(cls._tools.keys())


# =============================================================
# TOOL WRAPPER FUNCTIONS
# =============================================================

def _web_search(query: str) -> str:
    """Search the web and return scraped results."""
    from Core.web_searcher import search_and_scrape
    return search_and_scrape(query, num_results=3)


def _web_scrape(url: str) -> str:
    """Scrape text content from a specific URL."""
    from Core.web_searcher import scrape_url
    return scrape_url(url, timeout=5)


def _shell_execute(command: str) -> str:
    """Execute a shell command and return output."""
    from Core.workstation import AUTO, run
    if command.strip() in AUTO:
        return run(command.split(),lambda:False)[:3000]
    from Core.agent_executor import execute_command, is_command_safe
    if not is_command_safe(command):
        return f"Error: Command '{command}' is not in the safe list. Skipping."
    result = execute_command(command, timeout=30)
    if result["success"]:
        return result["output"][:3000] if result["output"] else "Command executed successfully (no output)."
    return f"Command failed: {result.get('error', 'Unknown error')}"


def _open_app(name: str) -> str:
    """Open a macOS application by name."""
    from Core.system_control import open_app
    success = open_app(name)
    return f"Opened {name}" if success else f"Could not find application: {name}"


def _open_url(url: str) -> str:
    """Open a URL in the default web browser."""
    import webbrowser
    if webbrowser.open(url):
        return f"Opened {url} in browser."
    return "Error: The browser could not open the page."


def _screen_capture() -> str:
    """Take a screenshot of the current screen. Returns the file path."""
    from Core.screen_capture import capture_screen
    path = capture_screen()
    return f"Screenshot saved to: {path}"


def _screen_read(query: str = "") -> str:
    from Core.controls import observe
    return observe(query) if query else observe()


def _screen_analyze(prompt: str) -> str:
    """Analyze the current screen with an LLM vision model."""
    from Core.screen_capture import capture_screen
    from Core.vision import analyze_screen_with_llm
    path = capture_screen()
    return analyze_screen_with_llm(path, prompt=prompt)


def _click_target(target: str, exact: bool = False) -> str:
    """Click on a text element visible on the screen."""
    from Core.screen_capture import capture_screen
    from Core.action_engine import click_text
    if exact:
        from Core.controls import click
        return click(target)
    path = capture_screen()
    try:
        success = click_text(target, path)
        return f"Clicked on '{target}'" if success else f"Could not find '{target}' on screen."
    finally:
        if path and os.path.isfile(path):
            os.unlink(path)


def _type_text(text: str) -> str:
    """Type text using the keyboard."""
    from Core.action_engine import type_text
    success = type_text(text)
    return "Typed successfully." if success else "Failed to type."


def _press_key(key: str) -> str:
    """Press a keyboard key (enter, tab, escape, space, etc)."""
    from Core.action_engine import press_key
    success = press_key(key)
    return f"Pressed {key}." if success else f"Failed to press {key}."


def _remember(category: str, key: str, value: str) -> str:
    """Store information in long-term memory."""
    from memory.manager import remember
    remember(category, key, value)
    return f"Remembered: [{category}] {key} = {value}"


def _recall(query: str) -> str:
    """Search long-term memory for relevant information."""
    from memory.context import build_memory_context
    result = build_memory_context(query)
    return result if result else "No relevant memories found."


def _llm_analyze(prompt: str, data: str = "") -> str:
    """Ask an LLM to analyze, summarize, or reason about data."""
    from groq import Groq
    from dotenv import load_dotenv
    load_dotenv()
    client = Groq(api_key=os.getenv("GROQ_API_KEY"))
    messages = [{"role": "user", "content": f"{prompt}\n\nData:\n{data}" if data else prompt}]
    try:
        model_name = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
        response = client.chat.completions.create(
            model=model_name,
            messages=messages,
            temperature=0.3,
            max_tokens=1000
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        return f"Error: LLM analysis error: {e}"


def _speak_to_user(message: str) -> str:
    """Speak a message to the user via TTS."""
    from voice.tts import speak_audio
    speak_audio(message)
    return f"Spoke to user: {message}"


_browser_instance = None
_browser_lock = threading.Lock()


def _get_browser():
    """Lazy-initialize a persistent Playwright browser."""
    global _browser_instance
    with _browser_lock:
        if _browser_instance is None:
            try:
                from playwright.sync_api import sync_playwright
                pw = sync_playwright().start()
                is_headless = os.getenv("ORION_BROWSER_HEADLESS", "true").lower() != "false"
                _browser_instance = pw.chromium.launch(headless=is_headless)
            except Exception as e:
                print(f"[BROWSER] Failed to launch: {e}")
                return None
        return _browser_instance


def _browser_read_page(url: str) -> str:
    """Navigate to a URL and extract the full text content of the page."""
    browser = _get_browser()
    if not browser:
        # Fallback to requests-based scraping
        from Core.web_searcher import scrape_url
        return scrape_url(url)
    try:
        page = browser.new_page()
        page.goto(url, timeout=15000, wait_until="domcontentloaded")
        content = page.inner_text("body")[:5000]
        page.close()
        return content
    except Exception as e:
        return f"Browser error: {e}"


def _browser_navigate(url: str, action: str = "click", selector: str = "") -> str:
    """Navigate to a URL and perform an action (click/fill/screenshot)."""
    browser = _get_browser()
    if not browser:
        # Fallback to requests-based scraping if headless playwright is unavailable
        from Core.web_searcher import scrape_url
        content = scrape_url(url)
        return f"Loaded webpage content via web scraper: {content[:1500]}"
    try:
        page = browser.new_page()
        page.goto(url, timeout=15000, wait_until="domcontentloaded")
        result = ""
        if action == "click" and selector:
            page.click(selector, timeout=5000)
            page.wait_for_timeout(1000)
            result = f"Clicked '{selector}'. Page title: {page.title()}"
        elif action == "fill" and selector:
            parts = selector.split("|", 1)
            if len(parts) == 2:
                page.fill(parts[0], parts[1], timeout=5000)
                result = f"Filled '{parts[0]}' with '{parts[1]}'."
            else:
                result = "Fill requires 'selector|value' format."
        elif action == "screenshot":
            path = "/tmp/orion_browser_screenshot.png"
            page.screenshot(path=path)
            result = f"Screenshot saved to {path}"
        elif action == "read":
            result = page.inner_text("body")[:5000]
        else:
            result = f"Page loaded: {page.title()}. Content: {page.inner_text('body')[:2000]}"
        page.close()
        return result
    except Exception as e:
        return f"Browser action error: {e}"


def _browser_screenshot(url: str) -> str:
    """Take a screenshot of a webpage."""
    return _browser_navigate(url, action="screenshot")


def _vision_browser_act(url: str, goal: str) -> str:
    """Use the Vision LLM to autonomously navigate a complex webpage."""
    from Core.vision_browser import vision_browser
    return vision_browser.execute_vision_task(url, goal)


def _python_interpreter(code: str) -> str:
    """Execute dynamic Python code to solve complex, undefined tasks."""
    try:
        from Core.interpreter import interpreter
        result = interpreter.execute(code)
        if result["success"]:
            return f"Execution successful.\nOutput:\n{result['output']}"
        else:
            return f"Execution failed.\nError:\n{result['error']}\nOutput:\n{result['output']}"
    except Exception as e:
        return f"Execution failed.\nError: {e}"


def _file_read(path: str, max_lines: int = 200, offset: int = 0) -> str:
    """Read contents of a file (text, code, json, markdown, or PDF)."""
    if not path or not path.strip():
        return "Error: File path cannot be empty."
    clean_path = os.path.abspath(os.path.expanduser(path.strip()))
    if not os.path.exists(clean_path):
        return f"Error: File not found at '{clean_path}'."
    if os.path.isdir(clean_path):
        return f"Error: Path '{clean_path}' is a directory, not a file. Use file_search to find files."

    # PDF support
    if clean_path.lower().endswith(".pdf"):
        try:
            import pypdf
            reader = pypdf.PdfReader(clean_path)
            total_pages = len(reader.pages)
            extracted = []
            for i, page in enumerate(reader.pages[:30]):
                text = page.extract_text() or ""
                if text.strip():
                    extracted.append(f"--- Page {i+1} ---\n{text.strip()}")
            full_text = "\n\n".join(extracted)
            if not full_text.strip():
                return f"PDF '{os.path.basename(clean_path)}' ({total_pages} pages) has no extractable text."
            lines = full_text.splitlines()
            total_lines = len(lines)
            selected = lines[offset:offset + max_lines]
            return f"[PDF: {os.path.basename(clean_path)} | Showing lines {offset+1}-{min(offset+max_lines, total_lines)} of {total_lines}]\n" + "\n".join(selected)
        except Exception as e:
            return f"Error reading PDF: {e}"

    # Text / Code / JSON / Markdown
    try:
        with open(clean_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        total_lines = len(lines)
        selected = lines[offset:offset + max_lines]
        header = f"[{os.path.basename(clean_path)} | Showing lines {offset+1}-{min(offset+max_lines, total_lines)} of {total_lines}]\n"
        return header + "".join(selected)
    except Exception as e:
        return f"Error reading file '{clean_path}': {e}"


def _file_write(path: str, content: str, append: bool = False, *, exclusive: bool = False) -> str:
    """Write or append text content to a file."""
    if not path or not path.strip():
        return "Error: File path cannot be empty."
    clean_path = os.path.abspath(os.path.expanduser(path.strip()))
    try:
        os.makedirs(os.path.dirname(clean_path), exist_ok=True)
        mode = "x" if exclusive else ("a" if append else "w")
        with open(clean_path, mode, encoding="utf-8") as f:
            f.write(content)
        action = "Appended to" if append else "Wrote"
        return f"Successfully {action.lower()} {len(content)} characters to '{clean_path}'."
    except Exception as e:
        return f"Error writing to file '{clean_path}': {e}"


def _file_search(pattern: str, directory: str = ".") -> str:
    """Search for files by name matching a glob pattern."""
    if not pattern or not pattern.strip():
        return "Error: Search pattern cannot be empty."
    clean_dir = os.path.abspath(os.path.expanduser(directory.strip()))
    if not os.path.exists(clean_dir):
        return f"Error: Directory '{clean_dir}' does not exist."

    import fnmatch
    matches = []
    max_matches = 50
    try:
        for root, dirs, files in os.walk(clean_dir):
            dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache"}]
            for fname in files:
                if fnmatch.fnmatch(fname.lower(), f"*{pattern.lower()}*"):
                    rel = os.path.relpath(os.path.join(root, fname), clean_dir)
                    matches.append(rel)
                    if len(matches) >= max_matches:
                        break
            if len(matches) >= max_matches:
                break
        if not matches:
            return f"No files matching '{pattern}' found in '{clean_dir}'."
        return f"Found {len(matches)} matching file(s) in '{clean_dir}':\n" + "\n".join(matches)
    except Exception as e:
        return f"Error searching files: {e}"


def _system_info() -> str:
    """Get real-time system resource statistics (CPU, RAM, Disk, Battery, Platform)."""
    try:
        import psutil
        import platform
        cpu_pct = psutil.cpu_percent(interval=0.1)
        cpu_cores = psutil.cpu_count(logical=True)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        info_lines = [
            f"OS: {platform.system()} {platform.release()} ({platform.machine()})",
            f"CPU Usage: {cpu_pct}% ({cpu_cores} logical cores)",
            f"RAM Usage: {mem.percent}% (Used: {mem.used // (1024*1024)}MB / Total: {mem.total // (1024*1024)}MB, Free: {mem.available // (1024*1024)}MB)",
            f"Disk Usage: {disk.percent}% (Used: {disk.used // (1024*1024*1024)}GB / Total: {disk.total // (1024*1024*1024)}GB, Free: {disk.free // (1024*1024*1024)}GB)",
        ]
        if hasattr(psutil, "sensors_battery"):
            battery = psutil.sensors_battery()
            if battery:
                plugged = "Plugged in" if battery.power_plugged else "On battery"
                info_lines.append(f"Battery: {battery.percent}% ({plugged})")
        return "\n".join(info_lines)
    except Exception as e:
        return f"Error retrieving system info: {e}"


def _process_manage(action: str = "list", filter_name: str = "", pid: Optional[int] = None) -> str:
    """List running processes or manage them by name or PID."""
    try:
        import psutil
        if action == "list":
            procs = []
            for p in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_percent']):
                try:
                    p_info = p.info
                    name = p_info.get('name', '') or ''
                    if not filter_name or filter_name.lower() in name.lower():
                        procs.append(p_info)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            procs.sort(key=lambda x: x.get('cpu_percent') or 0, reverse=True)
            top = procs[:25]
            if not top:
                return f"No processes matching '{filter_name}' found."
            lines = [f"{p['pid']:<8} {p.get('cpu_percent', 0.0):<6.1f}% {p.get('memory_percent', 0.0):<6.1f}% {p.get('name', 'unknown')}" for p in top]
            return f"{'PID':<8} {'CPU%':<7} {'MEM%':<7} {'NAME'}\n" + "\n".join(lines)
        elif action == "kill":
            if pid:
                p = psutil.Process(pid)
                p.terminate()
                return f"Terminated process with PID {pid} ({p.name()})."
            elif filter_name:
                killed = []
                for p in psutil.process_iter(['pid', 'name']):
                    try:
                        if filter_name.lower() == p.info.get('name', '').lower():
                            p.terminate()
                            killed.append(f"{p.info['name']} (PID {p.info['pid']})")
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue
                if not killed:
                    return f"No process named '{filter_name}' found to terminate."
                return f"Terminated process(es): {', '.join(killed)}"
            else:
                return "Error: Kill action requires either 'pid' or 'filter_name'."
        else:
            return f"Error: Unknown action '{action}'. Supported actions: 'list', 'kill'."
    except Exception as e:
        return f"Error managing processes: {e}"


def _check_emails(count: int = 5, unread_only: bool = True) -> str:
    """Check recent emails in inbox via IMAP."""
    from tools.email_tool import check_emails
    return check_emails(count=count, unread_only=unread_only)


def _draft_email(to_email: str, subject: str, body: str) -> str:
    """Draft an email for user review and preview."""
    from tools.email_tool import draft_email
    return draft_email(to_email=to_email, subject=subject, body=body)


def _send_email(to_email: str, subject: str, body: str) -> str:
    """Send an email with mandatory human-in-the-loop approval."""
    from tools.email_tool import send_email
    return send_email(to_email=to_email, subject=subject, body=body)


def _verify_screen(expect: str) -> str:
    """Ground-truth check: capture the screen, read it with OCR + a vision model,
    and judge whether the stated expectation is actually true on screen.

    Returns a string beginning with 'VERIFIED' or 'NOT VERIFIED' so callers (and
    the agent) can branch on the outcome. This is the agent's eyes — it confirms
    an action had the intended effect instead of assuming success.
    """
    if not expect or not str(expect).strip():
        return "NOT VERIFIED: no expectation was provided to check."
    try:
        from Core.screen_capture import capture_screen
        from Core.vision import extract_text, analyze_screen_with_llm
        path = capture_screen()
        ocr_text = extract_text(path)
        try:
            vision = analyze_screen_with_llm(
                path,
                prompt=("Describe concisely what is currently shown on this screen, "
                        "including any dialogs, errors, page titles or key UI state."))
        except Exception:
            vision = ""

        # Fast OCR heuristic: if expectation words are clearly present in on-screen OCR text
        expect_words = [w.lower() for w in re.findall(r'\b\w{3,}\b', expect)]
        combined = f"{ocr_text} {vision}".lower()
        matched = [w for w in expect_words if w in combined]
        if expect_words and len(matched) == len(expect_words):
            return f"VERIFIED: OCR ground-truth confirmed '{expect}' on screen."

        verdict = _llm_analyze(
            prompt=(
                "You are a strict verification judge for an autonomous agent. "
                "Decide whether the EXPECTATION is actually satisfied by the current "
                "screen, using the OCR text and the vision description as evidence. "
                "Reply with a single line that STARTS with exactly 'VERIFIED' if it "
                "is clearly satisfied, or 'NOT VERIFIED' if it is not (or is "
                "ambiguous), followed by a short reason citing the evidence.\n\n"
                f"EXPECTATION: {expect}"),
            data=f"OCR TEXT:\n{ocr_text[:2500]}\n\nVISION DESCRIPTION:\n{vision[:600]}",
        )
        verdict = (verdict or "").strip()
        if not verdict or verdict.startswith("Error:"):
            if expect_words and len(matched) >= max(1, len(expect_words) // 2):
                return f"VERIFIED: Found matching visual/OCR content on screen: {', '.join(matched)}"
            return f"NOT VERIFIED: Verification model unavailable and expectation not verified in OCR text."

        # Normalise so the prefix contract always holds.
        upper = verdict.upper()
        if upper.startswith("VERIFIED"):
            return "VERIFIED: " + verdict.split(":", 1)[-1].strip() if ":" in verdict else verdict
        if upper.startswith("NOT VERIFIED"):
            return verdict
        return "NOT VERIFIED: " + verdict
    except Exception as e:
        return f"NOT VERIFIED: verification could not run ({e})."


# =============================================================
# REGISTER ALL TOOLS
# =============================================================

def _check_service(url):
    import requests
    if not re.fullmatch(r"https://[a-z0-9-]+\.(?:onrender\.com|vercel\.app)(?:/(?:healthz?|status)?)?",url):
        return "Error: Invalid status URL."
    with requests.get(url,timeout=6,stream=True,allow_redirects=False) as response:
        return f"{url} returned HTTP {response.status_code}"


def register_all_tools():
    """Register all available tools. Called once at startup."""
    from Core.controls import tab, visual_region
    from Core.workstation import ram_report
    tools = [
        Tool("check_service","Check the HTTP status of a visible public Render or Vercel service.",
             {"url":"exact visible HTTPS endpoint"},_check_service,category="research",verification="HTTP response code"),
        Tool("tab_action", "Use the granted tab and inspect it again.",
             {"op":"scroll, type, select, upload or navigate", "target":"For browser elements copy the #number from the current Controls list, or use a unique exact label.", "value":"text or scroll direction +/-1", "url":"same-origin URL","upload":"user selected file path"},
             tab, is_safe=False, category="browser", verification="read updated tab"),
        Tool("visual_region", "Inspect a user-approved crop of the active window.",
             {"x":"left", "y":"top","width":"max 640","height":"max 400","prompt":"visual question"},
             visual_region, is_safe=False, category="vision"),
        Tool("web_search", "Search the web using DuckDuckGo and return scraped results from top pages.",
             {"query": "The search query string"}, _web_search, category="research", tier=1, risk_tier="safe"),

        Tool("web_scrape", "Scrape and extract text content from a specific URL.",
             {"url": "The full URL to scrape"}, _web_scrape, category="research", tier=1, risk_tier="safe"),

        Tool("browser_read_page", "Open a URL in a real browser and extract the full text content. Better than web_scrape for JavaScript-heavy sites.",
             {"url": "The URL to read"}, _browser_read_page, category="browser", tier=1, risk_tier="safe"),

        Tool("browser_navigate", "Navigate to a URL and perform an action: 'click' (selector), 'fill' (selector|value), 'screenshot', or 'read'.",
             {"url": "The URL to navigate to", "action": "click/fill/screenshot/read", "selector": "CSS selector or text (for click/fill)"}, _browser_navigate, is_safe=True, category="browser", tier=1, risk_tier="notify"),

        Tool("browser_screenshot", "Take a screenshot of a webpage.",
             {"url": "The URL to screenshot"}, _browser_screenshot, category="browser", tier=2, risk_tier="safe"),

        Tool("shell_execute", "Execute a safe shell command in the environment and return the output.",
             {"command": "The shell command to run"}, _shell_execute, is_safe=True, category="system", tier=1, risk_tier="notify"),

        Tool("open_app", "Open an application by name (e.g. 'Chrome', 'Terminal', 'VS Code').",
             {"name": "The application name"}, _open_app, is_safe=True, category="system", tier=2, risk_tier="notify"),

        Tool("open_url", "Open a URL in the default web browser.",
             {"url": "The URL to open"}, _open_url, is_safe=False, category="system", tier=2, risk_tier="notify"),

        Tool("screen_capture", "Take a screenshot of the current screen.",
             {}, _screen_capture, category="vision", tier=1, risk_tier="safe"),

        Tool("screen_read", "Read all visible text on the screen using OCR.",
             {"query": "Optional. Find controls in the current browser tab by short label or nearby text, including below the fold."}, _screen_read, category="vision", tier=1, risk_tier="safe"),

        Tool("screen_analyze", "Analyze the current screen with a vision LLM. Use for understanding UI elements, layouts, or visual content.",
             {"prompt": "What to look for or analyze on the screen"}, _screen_analyze, category="vision", tier=2, risk_tier="safe"),

        Tool("click_target", "Click on a text element visible on the screen.",
             {"target": "For browser controls copy the #number from the latest Controls list (for example #2). For desktop OCR use the full exact text."}, _click_target, is_safe=True, category="interaction", tier=1, risk_tier="notify"),

        Tool("type_text", "Type text using the keyboard at the current cursor position.",
             {"text": "The text to type"}, _type_text, is_safe=True, category="interaction", tier=2, risk_tier="notify"),

        Tool("press_key", "Press a keyboard key (enter, tab, escape, space, etc).",
             {"key": "The key to press"}, _press_key, is_safe=True, category="interaction", tier=2, risk_tier="notify"),

        Tool("file_read", "Read contents of a local file (code, text, json, yaml, logs, markdown, or PDF documents).",
             {"path": "File path to read", "max_lines": "Max lines to return (default 200)", "offset": "Line offset to start from (default 0)"}, _file_read, category="filesystem", tier=1, risk_tier="safe"),

        Tool("file_write", "Write or append text content to a local file. Creates parent directories automatically.",
             {"path": "File path to write", "content": "Text content to write", "append": "Whether to append to existing file (default False)"}, _file_write, is_safe=True, category="filesystem", tier=1, risk_tier="notify"),

        Tool("file_search", "Search for files by name matching a pattern in the current workspace or directory.",
             {"pattern": "Filename glob pattern (e.g. '*.py', 'test*', 'config')", "directory": "Directory to search (default '.')"}, _file_search, category="filesystem", tier=1, risk_tier="safe"),

        Tool("ram_report", "Read RAM usage and rank individual processes by resident memory.", {}, ram_report, category="system", verification="live psutil snapshot"),
        Tool("system_info", "Get real-time system metrics (CPU utilization %, core count, RAM usage, disk space, and battery status).",
             {}, _system_info, category="system", tier=1, risk_tier="safe"),

        Tool("process_manage", "List running processes sorted by resource consumption or terminate a specific process.",
             {"action": "Action to perform: 'list' or 'kill'", "filter_name": "Optional process name filter", "pid": "Optional PID to terminate"}, _process_manage, is_safe=True, category="system", tier=2, risk_tier="notify"),

        Tool("remember", "Store important information in long-term memory for future recall.",
             {"category": "Memory category (e.g. 'user_preferences', 'facts')", "key": "Short label", "value": "The information to remember"}, _remember, is_safe=True, category="memory", tier=2, risk_tier="notify"),

        Tool("recall", "Search long-term memory for information relevant to a query.",
             {"query": "What to search for in memory"}, _recall, category="memory", tier=2, risk_tier="safe"),

        Tool("llm_analyze", "Ask an LLM to analyze, compare, summarize, extract, or reason about text data. Use this for any data processing that requires intelligence.",
             {"prompt": "The analysis instruction", "data": "The data to analyze (optional)"}, _llm_analyze, category="reasoning", tier=1, risk_tier="safe"),

        Tool("speak_to_user", "Speak a message to the user via voice. Use sparingly for important updates.",
             {"message": "The message to speak"}, _speak_to_user, is_safe=True, category="communication", tier=2, risk_tier="notify"),
             
        Tool("vision_browser_act", "Open a visible browser window and autonomously perform a multi-step task using Vision AI.",
             {"url": "Starting URL", "goal": "The full multi-step task to accomplish on the web"}, _vision_browser_act, is_safe=True, category="browser", tier=2, risk_tier="notify"),

        Tool("python_interpreter", "Write and execute dynamic Python code locally to solve complex, undefined tasks. Use this for math, data conversion, advanced file extraction (like parsing PDFs), or anything that requires custom logic not available in standard tools. The code runs in the active workspace. Ensure you print the final result so you can observe it.",
             {"code": "The raw Python code string to execute"}, _python_interpreter, is_safe=True, category="system", tier=1, risk_tier="notify"),

        Tool("verify_screen", "Confirm that an action actually worked by looking at the screen with OCR + vision. Pass what you expect to be true now (e.g. 'the Render dashboard is open and shows a service named orion-api'). Returns 'VERIFIED: ...' or 'NOT VERIFIED: ...'. Use after any consequential step instead of assuming it succeeded.",
             {"expect": "A concrete, checkable statement about what should now be on screen"}, _verify_screen, category="vision", tier=1, risk_tier="safe"),

        Tool("check_emails", "Check your email inbox for recent or unread messages via secure IMAP.",
             {"count": "Number of emails to fetch (default 5)", "unread_only": "Whether to check unread only (default True)"}, _check_emails, category="communication", tier=2, risk_tier="safe"),

        Tool("draft_email", "Draft an email for user review and preview. Does NOT send.",
             {"to_email": "Recipient email", "subject": "Email subject", "body": "Email body content"}, _draft_email, category="communication", tier=2, risk_tier="safe"),

        Tool("send_email", "Send an email. MANDATORY: Requires explicit user verbal or written approval before dispatching.",
             {"to_email": "Recipient email address", "subject": "Email subject", "body": "Email body text"}, _send_email, is_safe=False, category="communication", tier=2, risk_tier="critical"),
    ]

    for tool in tools:
        ToolRegistry.register(tool)

    # Stage 3: Auto-discover and register any dynamic domain skills from skills/ directory
    try:
        from Core.skills.loader import default_skill_loader
        discovered_skills = default_skill_loader.discover_and_register()
        if discovered_skills:
            print(f"[SKILLS] Discovered and registered dynamic skills: {discovered_skills}")
    except Exception as e:
        print(f"[SKILLS] Skill auto-discovery notice: {e}")

    print(f"[AGENT] Registered {len(ToolRegistry._tools)} tools: {ToolRegistry.list_tools()}")


# Auto-register on import
register_all_tools()
