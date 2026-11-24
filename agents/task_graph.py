"""
ORION Task Graph Engine
DAG-based task decomposition and parallel execution.
Breaks complex goals into a graph of subtasks with dependencies,
then executes them in topological order with parallel independent nodes.
"""

import os
import re
import json
import time
import threading
import requests
from dataclasses import dataclass, field
from typing import Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from dotenv import load_dotenv
load_dotenv()


@dataclass
class TaskNode:
    id: str
    description: str
    tool: str
    tool_input: dict = field(default_factory=dict)
    depends_on: list = field(default_factory=list)
    status: str = "pending"  # pending | running | done | failed | skipped
    output: Any = None
    error: Optional[str] = None
    expect: Optional[str] = None

    @property
    def title(self) -> str:
        return self.description

    @property
    def dependencies(self) -> list:
        return self.depends_on


def check_action_stagnation(action_history: list, threshold: int = 3) -> bool:
    """
    Detect repetitive or circular failing actions.
    Returns True if the last `threshold` actions share identical signatures and failed.
    """
    if not action_history or len(action_history) < threshold:
        return False

    recent = action_history[-threshold:]
    signatures = []
    for item in recent:
        tool_name = item.get("tool") or item.get("action", "")
        tool_args = item.get("args") or item.get("tool_input") or item.get("action_input") or {}
        status = item.get("status", "failed")
        
        # Only treat as stagnated if failing
        if status not in ("failed", "error"):
            return False

        try:
            norm_args = json.dumps(tool_args, sort_keys=True)
        except Exception:
            norm_args = str(tool_args)

        signatures.append(f"{tool_name}:{norm_args}")

    # Check if all recent signatures match
    return len(set(signatures)) == 1


class TaskGraph:
    """
    A directed acyclic graph of tasks. Executes nodes respecting dependencies,
    running independent nodes in parallel via a thread pool.
    """

    def __init__(self, goal: str, nodes: list, ask_fn=None, repair_budget: int = 3, task_id: Optional[str] = None, store=None):
        self.goal = goal
        self._validate_nodes(nodes)
        self.nodes = {n.id: n for n in nodes}
        self.output_registry = {}  # node_id → output
        for n in nodes:
            if n.status == "done" and n.output is not None:
                self.output_registry[n.id] = n.output
        self._lock = threading.Lock()
        self.cancelled = False
        self.paused = False
        # Self-healing: how many times we may splice in repair steps, and which
        # failed nodes we've already tried to repair (so we never loop forever).
        self.ask_fn = ask_fn
        self._repair_budget = max(0, repair_budget)
        self._repairs_used = 0
        self._repaired = set()
        self.task_id = task_id
        self.store = store

    def save_checkpoint(self):
        """Save graph snapshot and node states to persistent TaskStore if configured."""
        if not self.store or not self.task_id:
            return
        for node in self.nodes.values():
            self.store.save_node(
                node_id=node.id,
                task_id=self.task_id,
                title=node.description,
                tool=node.tool,
                input_data=node.tool_input,
                dependencies=node.depends_on,
                status=node.status,
                output=node.output,
                error=node.error
            )
        snapshot = {
            "goal": self.goal,
            "nodes": {n.id: {"status": n.status, "output": str(n.output) if n.output else None} for n in self.nodes.values()},
            "repairs_used": self._repairs_used
        }
        self.store.create_checkpoint(self.task_id, snapshot)

    @classmethod
    def load_from_store(cls, task_id: str, store=None) -> "TaskGraph":
        """Load an existing task graph from persistent TaskStore for crash recovery or resumption."""
        if store is None:
            from Core.storage import default_task_store
            store = default_task_store
        task_data = store.get_task(task_id)
        if not task_data:
            raise ValueError(f"Task '{task_id}' not found in store")
        node_records = store.get_nodes_for_task(task_id)
        nodes = []
        for r in node_records:
            node = TaskNode(
                id=r["id"],
                description=r["title"],
                tool=r["tool"],
                tool_input=r.get("input_data", {}),
                depends_on=r.get("dependencies", []),
                status=r.get("status", "pending"),
                output=r.get("output"),
                error=r.get("error")
            )
            nodes.append(node)
        return cls(goal=task_data["goal"], nodes=nodes, task_id=task_id, store=store)

    @staticmethod
    def _validate_nodes(nodes: list):
        """Reject malformed graphs before any tool can run."""
        from agents.tool_registry import ToolRegistry

        if not nodes:
            raise ValueError("Task graph must contain at least one node.")
        if len(nodes) > 12:
            raise ValueError("Task graph exceeds the 12-node execution limit.")

        node_ids = [node.id for node in nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("Task graph contains duplicate node IDs.")

        known_ids = set(node_ids)
        for node in nodes:
            if not node.id or not node.tool:
                raise ValueError("Every task node needs an ID and tool.")
            if ToolRegistry.get(node.tool) is None:
                raise ValueError(f"Node '{node.id}' references unknown tool '{node.tool}'.")
            unknown = set(node.depends_on) - known_ids
            if unknown:
                raise ValueError(
                    f"Node '{node.id}' references unknown dependencies: {sorted(unknown)}"
                )
            if node.id in node.depends_on:
                raise ValueError(f"Node '{node.id}' cannot depend on itself.")

        visiting = set()
        visited = set()
        dependencies = {node.id: node.depends_on for node in nodes}

        def visit(node_id):
            if node_id in visiting:
                raise ValueError("Task graph contains a dependency cycle.")
            if node_id in visited:
                return
            visiting.add(node_id)
            for dependency_id in dependencies[node_id]:
                visit(dependency_id)
            visiting.remove(node_id)
            visited.add(node_id)

        for node_id in node_ids:
            visit(node_id)

    def _skip_blocked_nodes(self):
        """Mark nodes blocked by failed dependencies as skipped."""
        for node in self.nodes.values():
            if node.status != "pending":
                continue
            failed_dependencies = [
                dependency_id
                for dependency_id in node.depends_on
                if self.nodes[dependency_id].status in ("failed", "skipped")
            ]
            if failed_dependencies:
                node.status = "skipped"
                node.error = (
                    "Blocked by failed dependencies: "
                    + ", ".join(failed_dependencies)
                )

    def get_ready_nodes(self) -> list:
        """Return nodes whose dependencies are all 'done'."""
        self._skip_blocked_nodes()
        ready = []
        for node in self.nodes.values():
            if node.status != "pending":
                continue
            deps_met = all(
                self.nodes[dep_id].status == "done"
                for dep_id in node.depends_on
            )
            if deps_met:
                ready.append(node)
        return ready

    def _all_done(self) -> bool:
        """Check if all nodes are in a terminal state."""
        return all(
            n.status in ("done", "failed", "skipped")
            for n in self.nodes.values()
        )

    def _resolve_refs(self, tool_input: dict) -> dict:
        """Replace {ref:node_id} placeholders with actual outputs."""
        resolved = {}
        for key, value in tool_input.items():
            if isinstance(value, str) and value.startswith("{ref:") and value.endswith("}"):
                ref_id = value[5:-1]
                resolved[key] = str(self.output_registry.get(ref_id, f"[No output from {ref_id}]"))[:3000]
            else:
                resolved[key] = value
        return resolved

    def _run_node(self, node: TaskNode) -> Any:
        """Execute a single task node."""
        from agents.tool_registry import ToolRegistry

        node.status = "running"
        print(f"[GRAPH] Running: {node.id} — {node.description}")

        if self.store and self.task_id:
            try:
                self.store.save_node(
                    node_id=node.id,
                    task_id=self.task_id,
                    title=node.description,
                    tool=node.tool,
                    input_data=node.tool_input,
                    dependencies=node.depends_on,
                    status="running"
                )
                self.store.append_event(self.task_id, "node_started", {"node_id": node.id, "tool": node.tool}, node_id=node.id)
            except Exception as ex:
                print(f"[GRAPH] Store logging error: {ex}")

        try:
            resolved_input = self._resolve_refs(node.tool_input)
            result = ToolRegistry.execute(node.tool, allow_unsafe=True, **resolved_input)
            if isinstance(result, str) and result.startswith("Error"):
                raise RuntimeError(result)

            # --- OCR Verification ---
            if node.expect:
                print(f"[GRAPH] Verifying expectation: {node.expect}")
                verdict = ToolRegistry.execute("verify_screen", expect=node.expect)
                result = f"{result}\n[VERIFY] {verdict}"
                if str(verdict).lstrip().upper().startswith("NOT VERIFIED"):
                    raise RuntimeError(f"Verification Failed: {verdict}")
            # ------------------------

            node.output = result
            node.status = "done"

            with self._lock:
                self.output_registry[node.id] = result

            if self.store and self.task_id:
                try:
                    self.store.save_node(
                        node_id=node.id,
                        task_id=self.task_id,
                        title=node.description,
                        tool=node.tool,
                        input_data=node.tool_input,
                        dependencies=node.depends_on,
                        status="done",
                        output=result
                    )
                    self.store.append_event(
                        self.task_id,
                        "node_completed",
                        {"node_id": node.id, "status": "done", "output": str(result)[:300]},
                        node_id=node.id
                    )
                    self.save_checkpoint()
                except Exception as ex:
                    print(f"[GRAPH] Store checkpoint error: {ex}")

            print(f"[GRAPH] Done: {node.id} ({str(result)[:80]}...)")
            return result

        except Exception as e:
            node.status = "failed"
            node.error = str(e)
            if self.store and self.task_id:
                try:
                    self.store.save_node(
                        node_id=node.id,
                        task_id=self.task_id,
                        title=node.description,
                        tool=node.tool,
                        input_data=node.tool_input,
                        dependencies=node.depends_on,
                        status="failed",
                        error=str(e)
                    )
                    self.store.append_event(
                        self.task_id,
                        "node_failed",
                        {"node_id": node.id, "status": "failed", "error": str(e)},
                        node_id=node.id
                    )
                    self.save_checkpoint()
                except Exception as ex:
                    print(f"[GRAPH] Store error logging failed: {ex}")

            print(f"[GRAPH] Failed: {node.id} — {e}")
            return f"Error: {e}"

    # ── Dynamic self-healing: add/repair nodes at runtime ────────────────

    def add_node(self, node: TaskNode):
        """Splice a brand-new node into a graph that is already executing.

        Re-validates just this node (known tool, dependencies already present, no
        self-loop) so a runtime repair can never corrupt the graph."""
        from agents.tool_registry import ToolRegistry
        with self._lock:
            if node.id in self.nodes:
                raise ValueError(f"Node '{node.id}' already exists.")
            if not node.id or not node.tool:
                raise ValueError("A repair node needs an ID and a tool.")
            if ToolRegistry.get(node.tool) is None:
                raise ValueError(f"Repair node references unknown tool '{node.tool}'.")
            unknown = set(node.depends_on) - set(self.nodes.keys())
            if unknown:
                raise ValueError(f"Repair node depends on unknown nodes: {sorted(unknown)}")
            if node.id in node.depends_on:
                raise ValueError("A repair node cannot depend on itself.")
            self.nodes[node.id] = node
        print(f"[GRAPH] + inserted repair node: {node.id} — {node.description}")

    def _repoint_dependents(self, old_id: str, new_id: str):
        """Make everything that depended on a replaced node depend on its
        replacement instead — both the dependency edge AND any {ref:old_id}
        placeholders in the tool inputs — so the rest of the graph still flows."""
        old_ref, new_ref = "{ref:" + old_id + "}", "{ref:" + new_id + "}"
        for n in self.nodes.values():
            if n.id == new_id:
                continue
            if old_id in n.depends_on:
                n.depends_on = [new_id if d == old_id else d for d in n.depends_on]
            # Rewrite output references inside this node's inputs.
            for key, value in list(n.tool_input.items()):
                if isinstance(value, str) and value == old_ref:
                    n.tool_input[key] = new_ref

    def _repair_failed_node(self, node: TaskNode) -> bool:
        """Ask the LLM for a genuinely different way to get past a failed step and
        splice the proposed step(s) into the live graph. Returns True if the graph
        was changed (so execution should continue). Bounded by a repair budget and
        a once-per-node rule so it can never loop forever."""
        if (self._repairs_used >= self._repair_budget
                or node.id in self._repaired
                or len(self.nodes) >= 18):
            if self.ask_fn:
                try:
                    ans = self.ask_fn(f"I am completely stuck on step '{node.description}' and my repair budget is exhausted. How should I proceed?")
                    if ans:
                        node.error = f"{node.error}\nUser override: {ans}"
                        self._repaired.discard(node.id)
                        self._repairs_used = max(0, self._repairs_used - 1)
                except Exception:
                    pass
            return False
        self._repaired.add(node.id)
        self._repairs_used += 1

        plan = self._request_repair(node)
        if not plan:
            return False

        # A human decision is genuinely required — escalate instead of guessing.
        question = (plan.get("ask_user") or "").strip()
        if question and self.ask_fn:
            try:
                answer = self.ask_fn(question)
                print(f"[GRAPH] user guidance: {answer}")
                if answer:
                    node.error = f"{node.error}\nUser said: {answer}"
                    self._repaired.discard(node.id) # Give it one more try with the user's advice
            except Exception:
                pass

        strategy = plan.get("strategy", "insert")
        raw_nodes = plan.get("nodes", []) or []
        if strategy == "give_up" or not raw_nodes:
            if not question and self.ask_fn:
                try:
                    ans = self.ask_fn(f"I am unable to proceed with step '{node.description}'. I have no tools or plans that could plausibly work. What should I do?")
                    if ans:
                        node.error = f"{node.error}\nUser override: {ans}"
                        self._repaired.discard(node.id)
                except Exception:
                    pass
            return False

        new_nodes = []
        for nd in raw_nodes:
            nid = nd.get("id")
            if not nid or nid in self.nodes:
                continue
            try:
                incoming_deps = [d for d in nd.get("depends_on", []) if d in self.nodes or d in {x.get('id') for x in raw_nodes}]
                if strategy == "replace" and node.id in incoming_deps:
                    # A replacement node cannot depend on the failed node it replaces (avoids skipped deadlock)
                    incoming_deps = [d for d in incoming_deps if d != node.id] + [d for d in node.depends_on if d != node.id]
                new = TaskNode(
                    id=nid, description=nd.get("description", ""),
                    tool=nd.get("tool", "llm_analyze"),
                    tool_input=nd.get("tool_input", {}),
                    depends_on=list(set(incoming_deps)),
                    expect=nd.get("expect")
                )
                self.add_node(new)
                new_nodes.append(new)
            except Exception as e:
                print(f"[GRAPH] repair node rejected: {e}")

        if not new_nodes:
            return False

        if strategy == "replace":
            node.status = "skipped"
            # Dependents now wait on the replacement chain instead of the dead node.
            self._repoint_dependents(node.id, new_nodes[-1].id)
        else:  # "insert": retry the original work after the new prerequisite steps
            node.status = "pending"
            node.error = None
            with self._lock:
                node.depends_on = list(set(node.depends_on) | {n.id for n in new_nodes})
        print(f"[GRAPH] repaired '{node.id}' via {strategy} (+{len(new_nodes)} nodes)")
        return True

    def _request_repair(self, node: TaskNode) -> Optional[dict]:
        from agents.tool_registry import ToolRegistry
        from agents.prompts import get_repair_prompt
        done_outputs = "\n".join(
            f"[{nid}]: {str(out)[:300]}" for nid, out in self.output_registry.items()) or "(none yet)"
        user = (f"GOAL: {self.goal}\n\nFAILED STEP:\n  id={node.id}\n  description={node.description}\n"
                f"  tool={node.tool}\n  input={json.dumps(node.tool_input)[:400]}\n  error={node.error}\n\n"
                f"OUTPUTS ALREADY AVAILABLE:\n{done_outputs[:2000]}")
        try:
            from Core.providers import default_gateway
            response = default_gateway.complete(
                tier="complex",
                messages=[
                    {"role": "system", "content": get_repair_prompt(ToolRegistry.get_tool_descriptions(task_goal=node.title))},
                    {"role": "user", "content": user}
                ],
                temperature=0.3
            )
            content = response.content.strip()
            content = re.sub(r'```json\s*', '', content)
            content = re.sub(r'```\s*', '', content)
            match = re.search(r'\{[\s\S]*\}', content)
            return json.loads(match.group()) if match else None
        except Exception as e:
            print(f"[GRAPH] repair request failed: {e}")
            return None

    def execute(self, on_progress=None, max_workers=4) -> dict:
        """
        Execute the full DAG with parallel independent nodes.
        Returns the output_registry mapping node_id → result.
        """
        start = time.time()
        print(f"[GRAPH] Executing task graph for: {self.goal}")
        print(f"[GRAPH] {len(self.nodes)} nodes, max {max_workers} parallel workers")

        with ThreadPoolExecutor(max_workers=max(1, min(max_workers, 4))) as pool:
            iteration = 0
            while not self._all_done() and not self.cancelled:
                while self.paused and not self.cancelled:
                    time.sleep(0.5)
                if self.cancelled:
                    break

                ready = self.get_ready_nodes()

                if not ready:
                    # Check for deadlock (no ready nodes but not all done)
                    pending = [n for n in self.nodes.values() if n.status == "pending"]
                    if pending:
                        print(f"[GRAPH] WARNING: {len(pending)} nodes stuck (dependency deadlock?).")
                        for n in pending:
                            n.status = "failed"
                            n.error = "Dependency deadlock"
                    break

                # Submit ready nodes for parallel execution
                futures = {}
                for node in ready:
                    node.status = "running"
                    futures[pool.submit(self._run_node, node)] = node

                # Wait for this batch to complete
                for future in as_completed(futures):
                    node = futures[future]
                    try:
                        future.result()
                    except Exception as e:
                        node.status = "failed"
                        node.error = str(e)

                # ── Self-heal: try to repair newly-failed nodes before the next
                # round skips everything that depended on them. ──
                if not self.cancelled:
                    for node in [n for n in self.nodes.values() if n.status == "failed"]:
                        self._repair_failed_node(node)

                iteration += 1
                if on_progress:
                    done_count = sum(1 for n in self.nodes.values() if n.status == "done")
                    on_progress(done_count, len(self.nodes))

        elapsed = time.time() - start
        done_count = sum(1 for n in self.nodes.values() if n.status == "done")
        print(f"[GRAPH] Complete: {done_count}/{len(self.nodes)} nodes in {elapsed:.1f}s")

        if self.store and self.task_id:
            final_status = "done" if all(n.status == "done" for n in self.nodes.values()) else "failed"
            try:
                self.store.update_task_status(self.task_id, final_status)
                self.save_checkpoint()
            except Exception as ex:
                print(f"[GRAPH] Failed to finalize task status in store: {ex}")

        return self.output_registry

    def get_summary(self) -> str:
        """Get a human-readable summary of the graph execution."""
        lines = [f"Task Graph: {self.goal}"]
        for node in self.nodes.values():
            status_icon = {"done": "✅", "failed": "❌", "skipped": "⏭", "running": "🔄", "pending": "⏳"}.get(node.status, "?")
            output_preview = str(node.output)[:80] if node.output else (node.error or "—")
            lines.append(f"  {status_icon} {node.id}: {node.description} → {output_preview}")
        return "\n".join(lines)


def _default_ask_fn(question: str) -> Optional[str]:
    """Reach the user through the background human-in-the-loop channel, if wired."""
    try:
        from agents.background import BackgroundManager
        if getattr(BackgroundManager, "_notify_fn", None):
            return BackgroundManager.request_input(question)
    except Exception:
        pass
    return None


def decompose_goal(goal: str, ask_fn=None) -> Optional[TaskGraph]:
    """
    Use the LLM to decompose a complex goal into a TaskGraph DAG.
    Returns None if decomposition fails.
    """
    from agents.tool_registry import ToolRegistry
    from agents.prompts import get_decompose_prompt
    from Core.providers import default_gateway

    tool_descriptions = ToolRegistry.get_tool_descriptions(task_goal=goal)
    system_prompt = get_decompose_prompt(tool_descriptions)

    try:
        response = default_gateway.complete(
            tier="complex",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Goal: {goal}"}
            ],
            temperature=0.2
        )
        content = response.content.strip()

        # Parse JSON
        content = re.sub(r'```json\s*', '', content)
        content = re.sub(r'```\s*', '', content)
        match = re.search(r'\{[\s\S]*\}', content)
        if not match:
            print(f"[GRAPH] Could not parse decomposition: {content[:200]}")
            return None

        data = json.loads(match.group())
        nodes = []
        for node_data in data.get("nodes", []):
            nodes.append(TaskNode(
                id=node_data["id"],
                description=node_data.get("description", ""),
                tool=node_data.get("tool", "llm_analyze"),
                tool_input=node_data.get("tool_input", {}),
                depends_on=node_data.get("depends_on", []),
                expect=node_data.get("expect")
            ))

        if not nodes:
            return None

        graph = TaskGraph(goal=goal, nodes=nodes, ask_fn=ask_fn or _default_ask_fn)
        print(f"[GRAPH] Decomposed into {len(nodes)} nodes")
        return graph

    except Exception as e:
        print(f"[GRAPH] Decomposition error: {e}")
        return None


def execute_goal_as_graph(goal: str, speak_fn=None, ask_fn=None, on_graph_created=None) -> str:
    """
    High-level function: decompose a goal into a task graph and execute it.
    Falls back to the AgentLoop if decomposition fails.
    """
    ask_fn = ask_fn or _default_ask_fn
    graph = decompose_goal(goal, ask_fn=ask_fn)

    if graph is None:
        # Fallback to sequential agent loop (also self-healing + escalating).
        from agents.autonomous import AgentLoop
        agent = AgentLoop(goal=goal, speak_fn=speak_fn, ask_fn=ask_fn)
        if on_graph_created:
            on_graph_created(agent)
        return agent.run()

    if on_graph_created:
        on_graph_created(graph)

    # Execute the graph
    def _progress(done, total):
        if speak_fn and done > 0 and done % 2 == 0:
            speak_fn(f"Making progress... {done} of {total} steps done.")

    results = graph.execute(on_progress=_progress)

    # Synthesize results using the final node or LLM
    if results:
        # Combine all outputs for final synthesis
        from agents.tool_registry import ToolRegistry
        all_data = "\n\n".join(
            f"[{node_id}]: {str(output)[:1000]}"
            for node_id, output in results.items()
        )

        final_answer = ToolRegistry.execute(
            "llm_analyze",
            prompt=f"Synthesize the following research data into a comprehensive, polished answer for: {goal}. "
                   f"Be thorough but concise. Use natural language suitable for voice.",
            data=all_data[:6000]
        )
        return final_answer

    return "I completed the task graph but could not produce results."
