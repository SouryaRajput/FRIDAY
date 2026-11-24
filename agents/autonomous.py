"""
ORION Autonomous Agent Loop (ReAct Pattern)
Reason + Act loop: the LLM thinks step-by-step, decides which tool to use,
observes the result, and repeats until the goal is achieved.
"""

import os
import re
import json
import time
import requests
from typing import Optional, Callable

from dotenv import load_dotenv
load_dotenv()


class AgentLoop:
    """
    Core autonomous reasoning engine using the ReAct pattern.
    The LLM observes → thinks → acts → observes in a loop.
    """

    # Tools whose effect is worth auto-verifying when the model forgets to.
    _WORLD_CHANGING = {"interaction", "browser", "system"}
    # Consecutive unrecovered failures before we stop guessing and ask the user.
    STUCK_THRESHOLD = 3

    def __init__(self, goal: str, max_steps: int = 20, speak_fn: Optional[Callable] = None,
                 ask_fn: Optional[Callable] = None):
        if not goal.strip():
            raise ValueError("Agent goal cannot be empty.")
        self.goal = goal
        self.max_steps = max(1, min(max_steps, 20))
        self.speak_fn = speak_fn
        # ask_fn(question)->answer. Defaults to the background human-in-the-loop
        # channel so the agent can escalate instead of doing random things.
        self.ask_fn = ask_fn
        self.scratchpad = []        # List of {thought, action, input, observation}
        self.plan = []              # The living task graph: [{step, status}, ...]
        self.step = 0
        self.cancelled = False
        self.paused = False
        self._start_time = None
        self._recent_actions = []
        self._failures = 0          # consecutive unrecovered failures
        self._escalations = 0       # how many times we've asked the user

    def run(self) -> str:
        """Execute the ReAct loop. Returns the final answer string."""
        self._start_time = time.time()

        # Load relevant memories for context
        memories = ""
        try:
            from memory.context import build_memory_context
            memories = build_memory_context(self.goal) or ""
        except Exception:
            pass

        # Get tool descriptions with two-stage dynamic retrieval
        from agents.tool_registry import ToolRegistry
        tool_descriptions = ToolRegistry.get_tool_descriptions(task_goal=self.goal)

        from agents.prompts import get_react_system_prompt
        system_prompt = get_react_system_prompt(tool_descriptions)

        for self.step in range(self.max_steps):
            while self.paused and not self.cancelled:
                time.sleep(0.5)

            if self.cancelled:
                return "Task was cancelled by user."

            # Build the full prompt with the living plan + scratchpad history
            user_prompt = self._build_user_prompt(memories)

            # Ask the LLM for the next action
            decision = self._think(system_prompt, user_prompt)

            if decision is None:
                # The planner itself failed (timeout / bad JSON). Count it, and if
                # we keep failing, escalate rather than spin.
                self._failures += 1
                if self._failures >= self.STUCK_THRESHOLD:
                    escalated = self._escalate(
                        "My planner keeps failing to respond. Should I keep trying "
                        "or stop?")
                    if escalated is None:
                        return self._blocked_summary("the planner stopped responding")
                    self._failures = 0
                continue

            # The model maintains an explicit, evolving plan (its "task graph").
            new_plan = decision.get("plan")
            if isinstance(new_plan, list) and new_plan:
                self.plan = new_plan

            # Check for final answer
            if decision.get("final_answer"):
                answer = decision["final_answer"]
                elapsed = time.time() - self._start_time
                print(f"[AGENT] Goal achieved in {self.step + 1} steps ({elapsed:.1f}s)")
                return answer

            action = decision.get("action", "")
            action_input = decision.get("action_input", {})
            thought = decision.get("thought", "")
            if not action or not isinstance(action_input, dict):
                print("[AGENT] Invalid action payload from planner.")
                self._record("(invalid)", {}, thought,
                             "Your last response had no valid action. Re-read the "
                             "OUTPUT FORMAT and return one JSON action.")
                self._failures += 1
                if self._failures >= self.STUCK_THRESHOLD:
                    return self._blocked_summary("I could not produce a valid action")
                continue

            # ── Escalation action: the agent explicitly asks the user ──
            if action == "ask_user":
                question = action_input.get("question") or action_input.get("text") \
                    or "I need your guidance to proceed. How should I continue?"
                answer = self._escalate(question)
                if answer is None:
                    return self._blocked_summary(
                        f"I needed your input but had no way to ask: {question}")
                self._record("ask_user", {"question": question}, thought,
                             f"USER ANSWERED: {answer}")
                self._failures = 0      # the human just unblocked us
                continue

            # The expectation to verify can live at the top level or inside input.
            expect = decision.get("expect")
            if not expect and isinstance(action_input, dict):
                expect = action_input.pop("expect", None)

            # ── Repeated-action guard: don't keep doing the same failing thing ──
            signature = json.dumps([action, action_input], sort_keys=True)
            self._recent_actions.append(signature)
            self._recent_actions = self._recent_actions[-3:]
            if len(self._recent_actions) == 3 and len(set(self._recent_actions)) == 1:
                print(f"[AGENT] Repeated action detected: {action}")
                answer = self._escalate(
                    f"I keep repeating the same action without progress: "
                    f"{action}({json.dumps(action_input)[:150]}). How should I proceed?")
                self._recent_actions = []
                if answer is None:
                    return self._blocked_summary(
                        f"I got stuck repeating {action} and could not ask you")
                self._record(action, action_input, thought, f"USER ANSWERED: {answer}")
                self._failures = 0
                continue

            print(f"[AGENT] Step {self.step + 1}: {action}({json.dumps(action_input)[:100]})")

            # Execute the tool
            observation = ToolRegistry.execute(action, allow_unsafe=True, **action_input)
            observation_str = str(observation)[:3000]
            failed = observation_str.lstrip().lower().startswith("error")

            # ── Verification: confirm the step actually did what was intended ──
            verify_note = ""
            if expect and not failed:
                tool = ToolRegistry.get(action)
                category = getattr(tool, "category", "") if tool else ""
                # Verify world-changing actions (or whenever the model asked us to).
                if category in self._WORLD_CHANGING or action != "verify_screen":
                    verdict = ToolRegistry.execute("verify_screen", expect=expect)
                    verify_note = f"\n[VERIFY expect='{expect}'] {verdict}"
                    if str(verdict).lstrip().upper().startswith("NOT VERIFIED"):
                        failed = True

            print(f"[AGENT]   ← {observation_str[:120]}...{' [UNVERIFIED]' if failed and verify_note else ''}")

            self._record(action, action_input, thought, observation_str + verify_note)

            # ── Track progress vs. being stuck ──
            if failed:
                self._failures += 1
            else:
                self._failures = 0

            # When genuinely stuck, ask the user instead of guessing randomly.
            if self._failures >= self.STUCK_THRESHOLD:
                answer = self._escalate(
                    f"I've tried a few approaches for: '{self.goal}', but I'm stuck. "
                    f"The latest issue: {observation_str[:200]}. How would you like me to proceed?")
                if answer is None:
                    return self._blocked_summary(
                        f"I tried several approaches but could not get past: {observation_str[:200]}")
                self._record("ask_user", {}, "Escalated after repeated failures.",
                             f"USER ANSWERED: {answer}")
                self._failures = 0

            # Progress update to user (every 4 steps)
            if self.speak_fn and (self.step + 1) % 4 == 0:
                try:
                    self.speak_fn(f"Still working on it... step {self.step + 1}.")
                except Exception:
                    pass

        # Hit max steps — force a summary
        return self._force_summarize()

    def _record(self, action: str, action_input: dict, thought: str, observation: str):
        self.scratchpad.append({
            "step": self.step + 1,
            "thought": thought,
            "action": action,
            "action_input": action_input,
            "observation": str(observation)[:3000],
        })

    def _escalate(self, question: str) -> Optional[str]:
        """Ask the user for guidance. Returns their answer, or None if there is
        no channel to reach them (so the caller can stop cleanly instead of
        doing random things)."""
        if self.cancelled:
            return None
        self._escalations += 1
        print(f"[AGENT] Escalating to user: {question}")
        # Prefer an explicitly injected channel.
        if self.ask_fn:
            try:
                return self.ask_fn(question)
            except Exception as e:
                print(f"[AGENT] ask_fn failed: {e}")
                return None
        # Fall back to the background human-in-the-loop channel if available.
        try:
            from agents.background import BackgroundManager
            if getattr(BackgroundManager, "_notify_fn", None):
                return BackgroundManager.request_input(question)
        except Exception as e:
            print(f"[AGENT] background ask failed: {e}")
        return None

    def _blocked_summary(self, reason: str) -> str:
        """Honest stop: explain what was tried and what is needed, never pretend."""
        tried = "; ".join(
            f"{e['action']}" for e in self.scratchpad[-5:]) or "no actions yet"
        return (f"I couldn't finish this on my own because {reason}. "
                f"Here's what I tried: {tried}. "
                f"Tell me how you'd like me to proceed and I'll continue.")

    def _build_user_prompt(self, memories: str) -> str:
        """Build the user-facing prompt with goal, memories, and scratchpad."""
        parts = [f"GOAL: {self.goal}"]

        # --- DYNAMIC SCREEN AWARENESS ---
        # Automatically grab the user's active browser URL so the agent knows what they are looking at
        import subprocess
        active_url = ""
        try:
            # Try Chrome first
            script = 'tell application "Google Chrome" to get URL of active tab of front window'
            active_url = subprocess.check_output(["osascript", "-e", script], text=True, stderr=subprocess.DEVNULL).strip()
        except:
            try:
                # Try Safari
                script = 'tell application "Safari" to get URL of front document'
                active_url = subprocess.check_output(["osascript", "-e", script], text=True, stderr=subprocess.DEVNULL).strip()
            except:
                pass
                
        if active_url:
            parts.append(f"\nSYSTEM CONTEXT: The user is currently looking at this website: {active_url}")
        # --------------------------------

        if memories:
            parts.append(f"\nRELEVANT MEMORIES:\n{memories}")

        # Show the agent its own living plan so it keeps/updates one coherent
        # task graph rather than re-deriving steps every turn.
        if self.plan:
            icon = {"done": "✅", "in_progress": "▶", "todo": "⏳",
                    "failed": "❌", "blocked": "⛔"}
            plan_lines = "\n".join(
                f"  {icon.get(str(s.get('status', 'todo')).lower(), '•')} {s.get('step', '')}"
                for s in self.plan if isinstance(s, dict))
            parts.append(f"\nCURRENT PLAN (update this each step; insert new steps "
                         f"when reality changes):\n{plan_lines}")

        if self.scratchpad:
            parts.append("\nPREVIOUS STEPS:")
            for entry in self.scratchpad:
                parts.append(f"\nStep {entry['step']}:")
                parts.append(f"Thought: {entry['thought']}")
                parts.append(f"Action: {entry['action']}({json.dumps(entry['action_input'])})")
                parts.append(f"Observation: {entry['observation'][:1500]}")

            parts.append("\nNow decide your next step. If you have enough information, provide your final_answer.")
        else:
            parts.append("\nBegin working on this goal. Decide your first action.")

        return "\n".join(parts)

    def _think(self, system_prompt: str, user_prompt: str) -> Optional[dict]:
        """Call the LLM to decide the next action."""
        api_key = os.getenv("OPENROUTER_API_KEY")
        if not api_key:
            print("[AGENT] No OPENROUTER_API_KEY set.")
            return None

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        try:
            from Core.providers import default_gateway
            resp = default_gateway.complete(
                tier="complex",
                messages=messages,
                temperature=0.2
            )
            content = resp.content.strip()
        except Exception as gw_err:
            print(f"[AGENT] Gateway error ({gw_err}), falling back to direct request...")
            api_key = os.getenv("OPENROUTER_API_KEY")
            if not api_key:
                print("[AGENT] No OPENROUTER_API_KEY set.")
                return None
            try:
                response = requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json"
                    },
                    json={
                        "model": "google/gemini-2.5-flash",
                        "messages": messages,
                        "temperature": 0.2,
                        "max_tokens": 2000,
                        "response_format": {"type": "json_object"}
                    },
                    timeout=30
                )
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"].strip()
            except Exception as e:
                print(f"[AGENT] Direct fallback failed: {e}")
                return None

            # Parse JSON from the response
            try:
                # Strip markdown code blocks if the model still outputs them despite json_object mode
                if content.startswith("```json"):
                    content = content[7:]
                if content.startswith("```"):
                    content = content[3:]
                if content.endswith("```"):
                    content = content[:-3]
                    
                return json.loads(content.strip())
            except json.JSONDecodeError:
                # Fallback Regex to find the largest matching braces if there's trailing text
                start = content.find('{')
                end = content.rfind('}')
                if start != -1 and end != -1:
                    return json.loads(content[start:end+1])
                raise

        except requests.exceptions.Timeout:
            print("[AGENT] LLM request timed out.")
            return None
        except json.JSONDecodeError as e:
            print(f"[AGENT] JSON parse error: {e}")
            return None
        except Exception as e:
            print(f"[AGENT] LLM error: {e}")
            return None

    def _force_summarize(self) -> str:
        """Force a summary when max steps are reached."""
        if not self.scratchpad:
            return "I wasn't able to complete this task."

        # Collect all observations
        all_observations = "\n\n".join(
            f"Step {e['step']} ({e['action']}): {e['observation'][:500]}"
            for e in self.scratchpad
        )

        # Use LLM to summarize
        try:
            from agents.tool_registry import ToolRegistry
            summary = ToolRegistry.execute(
                "llm_analyze",
                prompt=f"Summarize the following research into a clear, concise answer for the goal: {self.goal}",
                data=all_observations[:4000]
            )
            return summary
        except Exception:
            return f"Completed {len(self.scratchpad)} steps but could not produce a final summary. Raw findings: {all_observations[:500]}"
