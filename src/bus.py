import asyncio
import inspect
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List


class EventBus:
    """Lightweight async pub/sub bus for observing parallel swarm activity."""

    def __init__(self):
        self._subscribers: Dict[str, List[Callable[[str, Dict[str, Any]], Any]]] = defaultdict(list)
        self.history: List[Dict[str, Any]] = []

    def subscribe(self, event_name: str, handler: Callable[[str, Dict[str, Any]], Any]) -> None:
        self._subscribers[event_name].append(handler)

    def subscribe_all(self, handler: Callable[[str, Dict[str, Any]], Any]) -> None:
        self._subscribers["*"].append(handler)

    async def emit(self, event_name: str, payload: Dict[str, Any]) -> None:
        record = {
            "event": event_name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        self.history.append(record)
        targets = list(self._subscribers.get(event_name, [])) + list(self._subscribers.get("*", []))
        for handler in targets:
            res = handler(event_name, payload)
            if inspect.isawaitable(res):
                await res
