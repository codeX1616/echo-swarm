import asyncio
import re
from typing import Any, Dict, List, Optional

from .bus import EventBus
from .types import PolicyDecision, TaskSpec


_DENY_PATTERNS = [
    re.compile(r"\brm\s+-rf\s+/\b", re.IGNORECASE),
    re.compile(r"\bsudo\b", re.IGNORECASE),
    re.compile(r"\bmkfs\b", re.IGNORECASE),
    re.compile(r"\bdd\s+if=", re.IGNORECASE),
    re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;", re.IGNORECASE),
]

_DESTRUCTIVE_PATTERNS = [
    re.compile(r"\b(delete|remove|rm|drop|wipe|truncate|reset\s+--hard|force-push|push\s+--force|kill)\b", re.IGNORECASE),
]

_SENSITIVE_PATHS = re.compile(r"(\.env|\.ssh/id_|credentials|secret|token|keychain)", re.IGNORECASE)


class SafetyGatekeeper:
    """
    Evaluates task risk and coordinates per-task HITL confirmations.
    Fails closed (returns False) on timeout or cancellation.
    """

    def __init__(self, event_bus: Optional[EventBus] = None, hitl_timeout: float = 60.0):
        self.event_bus = event_bus
        self.hitl_timeout = hitl_timeout
        self.pending: Dict[str, asyncio.Future] = {}
        self.pending_meta: Dict[str, Dict[str, Any]] = {}

    def evaluate(self, task: TaskSpec) -> PolicyDecision:
        text = f"{task.query} {task.parameters}"

        for pattern in _DENY_PATTERNS:
            if pattern.search(text):
                return PolicyDecision(
                    risk_level="destructive",
                    requires_hitl=False,
                    allowed=False,
                    reason=f"Blocked by denylist policy matching '{pattern.pattern}'",
                )

        if _SENSITIVE_PATHS.search(text):
            return PolicyDecision(
                risk_level="high",
                requires_hitl=True,
                allowed=True,
                reason="References potentially sensitive file or secret path",
            )

        if task.intent in {"run_command", "delete_file"} or any(p.search(text) for p in _DESTRUCTIVE_PATTERNS):
            is_destructive = any(p.search(text) for p in _DESTRUCTIVE_PATTERNS)
            return PolicyDecision(
                risk_level="destructive" if is_destructive else "medium",
                requires_hitl=is_destructive,
                allowed=True,
                reason="Destructive action requires explicit confirmation" if is_destructive else "Command execution permitted under read-only allowlist",
            )

        if task.intent == "send_email":
            return PolicyDecision(
                risk_level="medium",
                requires_hitl=False,
                allowed=True,
                reason="Email agent runs in draft-only mode (no external send)",
            )

        return PolicyDecision(
            risk_level="low",
            requires_hitl=False,
            allowed=True,
            reason="Low-risk read/analysis action",
        )

    async def request_confirmation(self, task: TaskSpec, decision: PolicyDecision, run_id: str) -> bool:
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self.pending[task.task_id] = future
        self.pending_meta[task.task_id] = {
            "run_id": run_id,
            "task_id": task.task_id,
            "intent": task.intent,
            "query": task.query,
            "risk_level": decision.risk_level,
            "reason": decision.reason,
        }

        if self.event_bus is not None:
            await self.event_bus.emit("agent_blocked_hitl", self.pending_meta[task.task_id])

        try:
            approved = await asyncio.wait_for(future, timeout=self.hitl_timeout)
            return bool(approved)
        except asyncio.TimeoutError:
            return False
        finally:
            self.pending.pop(task.task_id, None)
            self.pending_meta.pop(task.task_id, None)
            if self.event_bus is not None:
                await self.event_bus.emit("hitl_resolved", {"run_id": run_id, "task_id": task.task_id})

    def resolve(self, task_id: str, approved: bool) -> bool:
        fut = self.pending.get(task_id)
        if fut is None or fut.done():
            return False
        fut.set_result(bool(approved))
        return True

    def list_pending(self) -> List[Dict[str, Any]]:
        return [dict(v) for v in self.pending_meta.values()]
