import json
import os
import re
import urllib.request
from typing import Dict, List, Tuple

from .types import TaskSpec


_SEQUENTIAL_RE = re.compile(
    r"""(?:\s+(?:and\s+then|after\s+that|then)\s+|\s*;\s*)(?=(?:[^"']*"[^"']*"|[^"']*'[^"']*')*[^"']*$)""",
    re.IGNORECASE,
)
_PARALLEL_RE = re.compile(
    r"""(?:\s*,\s*and\s+|\s+(?:and|also|plus)\s+)(?=(?:[^"']*"[^"']*"|[^"']*'[^"']*')*[^"']*$)""",
    re.IGNORECASE,
)

_INTENT_KEYWORDS: Dict[str, List[str]] = {
    "system_status": ["system status", "cpu", "memory", "disk", "uptime", "health", "platform"],
    "music_mood": ["music", "song", "track", "playlist", "mood", "genre", "calm", "energetic", "recommend"],
    "open_file": ["open ", "read ", "inspect file", "view file", "readme"],
    "summarize_text": ["summarize", "summary", "recap", "condense", "synthesize", "combine"],
    "send_email": ["email", "mail", "draft message", "notify "],
    "run_command": ["run ", "execute ", "git status", "ls ", "delete ", "remove ", "rm "],
    "search_web": ["search", "look up", "research", "articles"],
}


def _classify_intent(clause: str) -> str:
    lowered = f" {clause.lower().strip()} "
    best_intent = "research_note"
    best_score = 0
    for intent, cues in _INTENT_KEYWORDS.items():
        score = sum(1 for cue in cues if cue in lowered)
        if score > best_score:
            best_score = score
            best_intent = intent
    return best_intent


class RouterAgent:
    """
    Plans a compound user query into parallel/sequential TaskSpecs using:
      1. Remote taskdag-router HTTP API (TASKDAG_ROUTER_URL) if configured & reachable
      2. Local sibling ../taskdag-router package if present
      3. Built-in zero-dependency quote-preserving DAG planner
    """

    def __init__(self, router_url: str | None = None):
        self.router_url = router_url or os.environ.get("TASKDAG_ROUTER_URL")

    def _plan_via_http(self, query: str) -> Tuple[List[TaskSpec], str] | None:
        if not self.router_url:
            return None
        url = self.router_url.rstrip("/") + "/plan"
        body = json.dumps({"query": query}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            specs = [
                TaskSpec(
                    task_id=str(t["task_id"]),
                    intent=str(t["intent"]),
                    query=str(t["query"]),
                    parameters=dict(t.get("parameters") or {}),
                    depends_on=list(t.get("depends_on") or []),
                    confidence=float(t.get("confidence", 1.0)),
                )
                for t in data.get("tasks", [])
            ]
            if specs:
                return specs, f"taskdag-router-http ({data.get('backend', 'remote')})"
        except Exception:
            return None
        return None

    def _plan_builtin(self, query: str) -> Tuple[List[TaskSpec], str]:
        raw_waves = [w.strip(" .,") for w in _SEQUENTIAL_RE.split(query.strip()) if w.strip(" .,")]
        if not raw_waves:
            return [], "builtin"

        specs: List[TaskSpec] = []
        prev_ids: List[str] = []
        counter = 1

        for wave_text in raw_waves:
            clauses = [c.strip(" .,") for c in _PARALLEL_RE.split(wave_text) if c.strip(" .,")]
            current_ids: List[str] = []
            for clause in clauses:
                tid = f"t{counter}"
                counter += 1
                intent = _classify_intent(clause)
                specs.append(
                    TaskSpec(
                        task_id=tid,
                        intent=intent,
                        query=clause,
                        parameters={"input_data": clause},
                        depends_on=list(prev_ids),
                        confidence=0.8,
                    )
                )
                current_ids.append(tid)
            prev_ids = current_ids

        return specs, "builtin"

    def plan(self, query: str) -> Tuple[List[TaskSpec], str]:
        http_res = self._plan_via_http(query)
        if http_res is not None:
            return http_res
        return self._plan_builtin(query)
