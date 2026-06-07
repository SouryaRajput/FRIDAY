import os
import base64
import json
import requests
import time
import threading
from pathlib import Path
from typing import Dict, List, Optional, Callable
from playwright.sync_api import sync_playwright, Page, BrowserContext

from dotenv import load_dotenv
load_dotenv()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")

MAX_STEPS = 25

# ─── User Credentials (from .env) ───
USER_EMAIL = os.environ.get("ORION_USER_EMAIL", "souryarajput11@gmail.com")
# Password array (ordered by priority)
USER_PASSWORDS = [
    "GreatSourya@7070",
    "TheGreatSourya@7070",
    "Sourya@123",
    "sourya@123"
]

# ─── Choice Pattern Learning DB ───
CHOICES_DB_FILE = Path(__file__).parent.parent / "memory" / "browser_choices.json"


def _load_choices_db() -> dict:
    """Load the persistent choice pattern database."""
    if CHOICES_DB_FILE.exists():
        try:
            with open(CHOICES_DB_FILE, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_choices_db(db: dict):
    """Save the choice pattern database."""
    try:
        with open(CHOICES_DB_FILE, "w") as f:
            json.dump(db, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[Vision Browser] ⚠️ Could not save choices DB: {e}")


class VisionBrowser:
    """
    Multi-Step Vision Browser Agent with:
    - Human-in-the-loop for captchas, OTPs, multi-option screens
    - Credential injection with password rotation for login flows
    - Choice pattern learning (asks user → learns → suggests)
    - Uses user's real Chrome profile (with all saved data)
    - Loop detection with forced ask_user escalation
    """

    def __init__(self):
        self.playwright = None
        self.browser = None
        self.context: BrowserContext = None
        self.page: Page = None
        self._speak_fn: Optional[Callable] = None
        self.user_instructions: List[str] = []

        # Track password rotation state per session
        self.password_index = 0

        # Loop tracking: count consecutive loop detections
        self._consecutive_loops = 0

    def _speak(self, msg: str):
        """Speak to the user if a TTS function is available."""
        if self._speak_fn:
            self._speak_fn(msg)
        print(f"[Vision Browser] 🗣️ {msg}")

    def _ask_user(self, question: str) -> str:
        """Ask the user a question via voice and wait for response."""
        try:
            from agents.background import BackgroundManager
            return BackgroundManager.request_input(question)
        except Exception:
            self._speak(question)
            return ""

    def _ensure_browser(self):
        if self.browser is None:
            print("[Vision Browser] 🌐 Launching Chrome with your profile...")
            self.playwright = sync_playwright().start()

            # Use user's real Chrome profile so all cookies, sessions, extensions are present.
            # We copy the profile data into a Playwright-managed persistent context.
            chrome_user_data = os.path.expanduser(
                "~/Library/Application Support/Google/Chrome"
            )

            try:
                self.context = self.playwright.chromium.launch_persistent_context(
                    user_data_dir=chrome_user_data,
                    headless=False,
                    channel="chrome",
                    viewport={'width': 1280, 'height': 900},
                    args=[
                        "--profile-directory=Default",
                        "--disable-blink-features=AutomationControlled",
                    ],
                    ignore_default_args=["--enable-automation"],
                )
                self.browser = True  # Flag to indicate browser is alive
            except Exception as e:
                print(f"[Vision Browser] ⚠️ Chrome profile failed ({e}), falling back to fresh context")
                try:
                    self.browser = self.playwright.chromium.launch(
                        headless=False,
                        channel="chrome"
                    )
                except Exception:
                    self.browser = self.playwright.chromium.launch(headless=False)

                self.context = self.browser.new_context(
                    viewport={'width': 1280, 'height': 900},
                    user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36'
                )

    def _inject_bounding_boxes(self, page: Page) -> List[dict]:
        js_code = """
        () => {
            document.querySelectorAll('.orion-overlay').forEach(el => el.remove());

            let selectors = 'a, button, input, textarea, select, [role="button"], [role="link"], [role="tab"], [role="menuitem"], [tabindex], [onclick], label[for], summary';
            let elements = document.querySelectorAll(selectors);
            let elementList = [];
            let counter = 1;

            elements.forEach((el) => {
                let rect = el.getBoundingClientRect();
                let style = window.getComputedStyle(el);

                if (rect.width < 5 || rect.height < 5) return;
                if (style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') return;
                if (rect.top > window.innerHeight || rect.bottom < 0) return;

                let box = document.createElement('div');
                box.className = 'orion-overlay';
                box.style.cssText = `position:fixed; left:${rect.left}px; top:${rect.top}px; width:${rect.width}px; height:${rect.height}px; border:2px solid #FF0000; background:rgba(255,0,0,0.08); z-index:999999; pointer-events:none;`;

                let label = document.createElement('div');
                label.className = 'orion-overlay';
                label.style.cssText = `position:fixed; left:${rect.left}px; top:${Math.max(0, rect.top - 16)}px; background:#FF0000; color:#FFF; font:bold 11px monospace; padding:1px 4px; z-index:1000000; pointer-events:none;`;
                label.innerText = counter;

                document.body.appendChild(box);
                document.body.appendChild(label);

                let elText = (el.innerText || el.value || el.placeholder || el.title || el.alt || el.getAttribute('aria-label') || '').substring(0, 80).trim();

                elementList.push({
                    id: counter,
                    tag: el.tagName.toLowerCase(),
                    type: el.type || '',
                    text: elText,
                    placeholder: el.placeholder || '',
                    href: el.href || ''
                });
                counter++;
            });
            return elementList;
        }
        """
        return page.evaluate(js_code)

    def _screenshot_to_base64(self, page: Page) -> str:
        screenshot_bytes = page.screenshot(
            full_page=False,
            type="jpeg",
            quality=70
        )
        return base64.b64encode(screenshot_bytes).decode('utf-8')

    def _detect_multi_option_screen(self, elements: List[dict]) -> Optional[List[dict]]:
        """
        Detect if the page is presenting multiple exclusive choices (e.g.
        "Use passkey" vs "Use backup codes" vs "Verify with SMS").
        Returns the list of option elements if detected, else None.
        """
        # Look for button-like elements that are clearly alternative choices
        buttons = [
            e for e in elements
            if e['tag'] in ('button', 'a')
            and e['text']
            and len(e['text']) > 3
            and not e['text'].lower().startswith('sign')  # Skip generic sign-in/sign-up
        ]

        # Heuristic: if there are 2-5 prominent buttons visible with distinct text,
        # and none of them are simple navigation ("Home", "Back"), it's likely a choice screen
        choice_keywords = [
            "passkey", "security key", "authenticator", "backup",
            "sms", "text message", "phone", "email", "verify",
            "something else", "another way", "different method",
            "continue with", "sign in with", "log in with"
        ]

        matching = []
        for b in buttons:
            text_lower = b['text'].lower()
            if any(kw in text_lower for kw in choice_keywords):
                matching.append(b)

        if len(matching) >= 2:
            return matching
        return None

    def _get_learned_choice(self, site: str, option_texts: List[str]) -> Optional[str]:
        """Check if we have a learned pattern for this type of choice on this site."""
        db = _load_choices_db()
        site_key = site.split("//")[-1].split("/")[0].replace("www.", "")

        # Create a normalized key from the sorted option texts
        options_key = "|".join(sorted(t.lower().strip() for t in option_texts))

        site_choices = db.get(site_key, {})
        entry = site_choices.get(options_key)

        if entry and isinstance(entry, dict):
            count = entry.get("count", 0)
            choice = entry.get("choice", "")
            if count >= 3:
                # High confidence — we know what the user wants
                return choice
            elif count >= 1:
                # Some data — suggest but confirm
                return f"SUGGEST:{choice}"
        return None

    def _learn_choice(self, site: str, option_texts: List[str], user_choice: str):
        """Record the user's choice for this site/options combo."""
        db = _load_choices_db()
        site_key = site.split("//")[-1].split("/")[0].replace("www.", "")

        options_key = "|".join(sorted(t.lower().strip() for t in option_texts))

        if site_key not in db:
            db[site_key] = {}

        existing = db[site_key].get(options_key, {})
        if isinstance(existing, dict) and existing.get("choice") == user_choice:
            existing["count"] = existing.get("count", 0) + 1
        else:
            existing = {"choice": user_choice, "count": 1}

        db[site_key][options_key] = existing
        _save_choices_db(db)

    def _ask_vision_llm(self, goal: str, screenshot_b64: str, elements: List[dict],
                        step: int, history: List[str], extra_context: str = "") -> dict:

        element_summary = "\n".join(
            f"  [{e['id']}] <{e['tag']}> \"{e['text'][:60]}\" {('(placeholder: ' + e['placeholder'] + ')') if e['placeholder'] else ''} {('→ ' + e['href'][:80]) if e['href'] else ''}"
            for e in elements[:80]
        )

        history_text = "\n".join(f"  Step {i+1}: {h}" for i, h in enumerate(history[-8:])) if history else "  (none yet)"

        current_password = USER_PASSWORDS[self.password_index] if self.password_index < len(USER_PASSWORDS) else USER_PASSWORDS[0]

        cred_context = f"""
USER CREDENTIALS:
  Email: {USER_EMAIL}
  Password (attempt #{self.password_index + 1}): {current_password}

For new signups, ALWAYS use '{USER_PASSWORDS[0]}' as the password.
"""

        prompt = f"""You are ORION's Browser Automation Agent. You control a real browser.

GOAL: {goal}

STEP: {step}/{MAX_STEPS}
{cred_context}
{extra_context}

PREVIOUS ACTIONS:
{history_text}

INTERACTIVE ELEMENTS ON SCREEN:
{element_summary}

Return ONLY a JSON object:
{{
    "action": "click" | "type" | "press_key" | "scroll" | "goto" | "ask_user" | "check_status" | "done",
    "element_id": 5,
    "text": "text to type or url",
    "key": "Enter",
    "direction": "down",
    "question": "question for the user",
    "key_to_save": "field name for memory",
    "reasoning": "why this action"
}}

ACTIONS:
- click: Click element by ID.
- type: Type text into element by ID. For emails use user's email. For passwords use the provided password.
- press_key: Press a key (Enter, Tab, Escape, etc).
- scroll: Scroll up or down.
- goto: Navigate to a URL.
- ask_user: Ask the user when stuck. Put question in "question".
- check_status: Take a fresh screenshot to re-evaluate.
- done: Goal fully achieved.

CRITICAL RULES:
1. If you see MULTIPLE OPTIONS (like "Use passkey" vs "Use SMS"), you MUST use "ask_user" to ask which one the user wants. NEVER pick one yourself.
2. If the password failed, the system increments the password automatically. Just re-type the new password.
3. For unknown personal info during signup, use "ask_user" with "key_to_save" so it gets memorized.
4. NEVER repeat the same failing action. If something didn't work, try something else or ask_user.
5. If the user gave live instructions, follow them precisely.
"""

        payload = {
            "model": "openai/gpt-4o-mini",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{screenshot_b64}"
                            }
                        }
                    ]
                }
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
            "max_tokens": 400
        }

        headers = {
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json"
        }

        r = requests.post("https://openrouter.ai/api/v1/chat/completions", json=payload, headers=headers, timeout=30)
        r.raise_for_status()

        content = r.json()['choices'][0]['message']['content'].strip()
        if content.startswith("```json"): content = content[7:]
        if content.startswith("```"): content = content[3:]
        if content.endswith("```"): content = content[:-3]

        return json.loads(content.strip())

    def _execute_action(self, page: Page, decision: dict, elements: List[dict]) -> str:
        action = decision.get("action", "done")
        element_id = decision.get("element_id")
        text = decision.get("text", "")
        key = decision.get("key", "")
        direction = decision.get("direction", "down")
        reasoning = decision.get("reasoning", "")
        question = decision.get("question", "")
        key_to_save = decision.get("key_to_save", "")

        print(f"[Vision Browser] 🎯 Action: {action.upper()} | {reasoning}")

        try:
            if action == "done":
                return f"DONE: {reasoning}"

            elif action == "goto":
                url = text if text.startswith("http") else f"https://{text}"
                page.goto(url, timeout=15000)
                try:
                    page.wait_for_load_state("networkidle", timeout=2000)
                except Exception: pass
                return f"Navigated to {url}"

            elif action == "click" and element_id:
                idx = int(element_id) - 1
                js = f"""
                (() => {{
                    let els = document.querySelectorAll('a, button, input, textarea, select, [role="button"], [role="link"], [role="tab"], [role="menuitem"], [tabindex], [onclick], label[for], summary');
                    let visible = [];
                    els.forEach(el => {{
                        let r = el.getBoundingClientRect();
                        let s = window.getComputedStyle(el);
                        if (r.width >= 5 && r.height >= 5 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0' && r.top <= window.innerHeight && r.bottom >= 0) {{
                            visible.push(el);
                        }}
                    }});
                    if (visible[{idx}]) {{
                        visible[{idx}].scrollIntoView({{block: 'center'}});
                        visible[{idx}].click();
                        return true;
                    }}
                    return false;
                }})()
                """
                success = page.evaluate(js)
                try:
                    page.wait_for_load_state("networkidle", timeout=1500)
                except Exception: pass
                return f"Clicked element {element_id}" if success else f"Element {element_id} not found"

            elif action == "type" and element_id:
                idx = int(element_id) - 1
                js_focus = f"""
                (() => {{
                    let els = document.querySelectorAll('a, button, input, textarea, select, [role="button"], [role="link"], [role="tab"], [role="menuitem"], [tabindex], [onclick], label[for], summary');
                    let visible = [];
                    els.forEach(el => {{
                        let r = el.getBoundingClientRect();
                        let s = window.getComputedStyle(el);
                        if (r.width >= 5 && r.height >= 5 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0' && r.top <= window.innerHeight && r.bottom >= 0) {{
                            visible.push(el);
                        }}
                    }});
                    if (visible[{idx}]) {{
                        visible[{idx}].focus();
                        visible[{idx}].value = '';
                        return true;
                    }}
                    return false;
                }})()
                """
                focused = page.evaluate(js_focus)
                if focused:
                    page.keyboard.type(text, delay=5)
                    return f"Typed '{text}' into element {element_id}"
                return f"Could not focus element {element_id}"

            elif action == "press_key":
                page.keyboard.press(key)
                try:
                    page.wait_for_load_state("networkidle", timeout=1500)
                except Exception: pass
                return f"Pressed {key}"

            elif action == "scroll":
                pixels = 600 if direction == "down" else -600
                page.evaluate(f"window.scrollBy(0, {pixels})")
                time.sleep(0.2)
                return f"Scrolled {direction}"

            elif action == "ask_user":
                response = self._ask_user(question)

                # Save to memory if a key was provided
                if key_to_save and response:
                    try:
                        from memory.manager import remember
                        remember("user", key_to_save, response)
                        self._speak(f"I'll remember your {key_to_save} for next time.")
                    except Exception as e:
                        print(f"[Vision Browser Memory Error] {e}")

                return f"User responded: {response}"

            elif action == "check_status":
                return "Checking current status..."

            else:
                return f"Unknown action: {action}"

        except Exception as e:
            return f"Action failed: {e}"

    def _detect_loop(self, history: List[str]) -> bool:
        if len(history) < 3:
            return False
        last_3 = history[-3:]
        actions = [h.split(" → ")[0].strip() if " → " in h else h for h in last_3]
        return len(set(actions)) == 1

    def execute_vision_task(self, url: str, goal: str, speak_fn: Callable = None) -> str:
        self._speak_fn = speak_fn
        self.password_index = 0
        self._consecutive_loops = 0
        self.user_instructions.clear()
        self._ensure_browser()

        print(f"\n[Vision Browser] 👁️ Starting multi-step task: {goal}")
        self.page = self.context.new_page()

        try:
            nav_url = url if url.startswith("http") else f"https://{url}"
            self.page.goto(nav_url, timeout=20000)
            try:
                self.page.wait_for_load_state("networkidle", timeout=2000)
            except Exception: pass
        except Exception as e:
            print(f"[Vision Browser] ⚠️ Navigation failed: {e}")

        history = []
        extra_context = ""

        for step in range(1, MAX_STEPS + 1):
            print(f"\n[Vision Browser] ═══ Step {step}/{MAX_STEPS} ═══")

            # ── Loop detection: FORCE ask_user ──
            if self._detect_loop(history):
                self._consecutive_loops += 1

                # Force immediate human intervention
                self._speak("I'm stuck and need your help.")
                response = self._ask_user("I keep trying the same thing and it's not working. What should I do next?")
                history.append(f"ask_user (loop rescue) → User: {response}")

                # Inject the user's response as a live instruction for the next step
                if response:
                    extra_context = f"\nCRITICAL USER INSTRUCTION: {response}\nFollow this instruction EXACTLY. Do NOT repeat previous actions."

                self._consecutive_loops = 0
                continue
            else:
                self._consecutive_loops = 0

            try:
                elements = self._inject_bounding_boxes(self.page)
                screenshot_b64 = self._screenshot_to_base64(self.page)

                # ── Multi-option detection: ask before clicking ──
                multi_options = self._detect_multi_option_screen(elements)
                if multi_options and not extra_context.startswith("\nCRITICAL USER INSTRUCTION"):
                    option_texts = [o['text'] for o in multi_options]
                    current_url = self.page.url

                    # Check if we've learned this pattern
                    learned = self._get_learned_choice(current_url, option_texts)

                    if learned and not learned.startswith("SUGGEST:"):
                        # High confidence — auto-select
                        self._speak(f"Choosing {learned} based on your past preference.")
                        extra_context = f"\nUSER PREFERENCE: Click the option containing '{learned}'. This is based on past choices."
                    elif learned and learned.startswith("SUGGEST:"):
                        # Some data — suggest but confirm
                        suggestion = learned.replace("SUGGEST:", "")
                        response = self._ask_user(f"I see multiple options. Should I pick '{suggestion}'?")
                        resp_lower = response.lower().strip()
                        if resp_lower in ("yes", "yeah", "yep", "sure", "haan", "ok", "okay", "do it", "go ahead"):
                            extra_context = f"\nUSER CONFIRMED: Click the option containing '{suggestion}'."
                            self._learn_choice(current_url, option_texts, suggestion)
                        else:
                            # User said something else — treat as their choice
                            extra_context = f"\nUSER CHOSE: {response}. Click the option matching this."
                            self._learn_choice(current_url, option_texts, response)
                    else:
                        # No data — ask user
                        options_str = ", ".join(f"'{t}'" for t in option_texts[:5])
                        response = self._ask_user(
                            f"I see multiple options: {options_str}. Which one should I pick?"
                        )
                        if response:
                            extra_context = f"\nUSER CHOSE: {response}. Click the option that best matches this."
                            # Learn the choice
                            self._learn_choice(current_url, option_texts, response)

                    history.append(f"multi_option_detect → asked user, options: {option_texts}")

                # Check for live instructions injected by the user while running
                if self.user_instructions:
                    instructions = "\n".join(f"- {msg}" for msg in self.user_instructions)
                    extra_context += f"\nLIVE INSTRUCTIONS FROM USER:\n{instructions}"
                    self.user_instructions.clear()

                decision = self._ask_vision_llm(goal, screenshot_b64, elements, step, history, extra_context)

                result = self._execute_action(self.page, decision, elements)
                history.append(f"{decision.get('action', '?')} → {result}")

                action = decision.get("action", "")

                # Clear one-shot extra context after it's been used
                if extra_context.startswith("\nCRITICAL USER INSTRUCTION") or extra_context.startswith("\nUSER CHOSE") or extra_context.startswith("\nUSER CONFIRMED") or extra_context.startswith("\nUSER PREFERENCE"):
                    extra_context = ""

                # Intelligent password rotation on failure
                if action == "type" and "password" in decision.get("reasoning", "").lower():
                    # Give the page a moment to validate
                    try:
                        self.page.wait_for_load_state("networkidle", timeout=2000)
                    except Exception: pass

                    try:
                        page_text = self.page.inner_text("body")[:500].lower()
                        if any(err in page_text for err in ["wrong password", "incorrect password", "invalid password", "login failed"]):
                            self.password_index += 1
                            if self.password_index < len(USER_PASSWORDS):
                                self._speak(f"Password failed. Trying option {self.password_index + 1}.")
                                extra_context = "\nIMPORTANT: Previous password failed. Use the NEW password from USER CREDENTIALS."
                            else:
                                self._speak("All saved passwords failed.")
                                user_resp = self._ask_user("All my saved passwords failed. Please type the correct password manually and say 'done'.")
                                if user_resp:
                                    history.append(f"User handled password: {user_resp}")
                                    extra_context = ""
                    except Exception:
                        pass

                if action == "done":
                    print(f"\n[Vision Browser] ✅ Goal achieved in {step} steps!")
                    self.page.close()
                    return f"Task completed successfully: {decision.get('reasoning', result)}"

            except Exception as e:
                error_msg = f"Error at step {step}: {e}"
                print(f"[Vision Browser] ❌ {error_msg}")
                history.append(error_msg)

        summary = "\n".join(history[-10:])
        self._speak(f"I've used all {MAX_STEPS} steps. The page is still open.")
        return f"Reached max steps ({MAX_STEPS}). Recent actions:\n{summary}"


vision_browser = VisionBrowser()
