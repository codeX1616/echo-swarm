from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class TaskSpec:
    task_id: str
    intent: str
    query: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    depends_on: List[str] = field(default_factory=list)
    confidence: float = 1.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PolicyDecision:
    risk_level: str  # low | medium | high | destructive
    requires_hitl: bool
    allowed: bool
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AgentResult:
    task_id: str
    agent_name: str
    intent: str
    status: str  # success | failed | aborted | skipped
    output: Any = None
    error: Optional[str] = None
    duration_ms: int = 0
    policy: Optional[PolicyDecision] = None

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        if self.policy is not None:
            data["policy"] = self.policy.to_dict()
        return data


@dataclass
class SwarmRun:
    run_id: str
    query: str
    router_backend: str
    status: str  # success | partial | failed
    tasks: List[TaskSpec]
    results: List[AgentResult]
    synthesis: str
    total_duration_ms: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "query": self.query,
            "router_backend": self.router_backend,
            "status": self.status,
            "tasks": [t.to_dict() for t in self.tasks],
            "results": [r.to_dict() for r in self.results],
            "synthesis": self.synthesis,
            "total_duration_ms": self.total_duration_ms,
        }
