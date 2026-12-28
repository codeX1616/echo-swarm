import asyncio
import time
import uuid
from typing import Dict, List, Optional

from .agents import AgentRegistry, SynthesizerAgent
from .bus import EventBus
from .router_adapter import RouterAgent
from .safety import SafetyGatekeeper
from .store import RunStore
from .types import AgentResult, SwarmRun, TaskSpec


class EchoSwarm:
    """
    Async multi-agent DAG orchestrator combining:
      - RouterAgent (taskdag-router HTTP or built-in planner)
      - AgentRegistry (specialist worker pool)
      - SafetyGatekeeper (policy + per-task HITL confirmation)
      - EventBus + optional SQLite RunStore
      - SynthesizerAgent (final aggregated response)
    """

    def __init__(
        self,
        max_concurrency: int = 4,
        hitl_timeout: float = 60.0,
        workspace_root: Optional[str] = None,
        store: Optional[RunStore] = None,
        router: Optional[RouterAgent] = None,
        registry: Optional[AgentRegistry] = None,
    ):
        self.bus = EventBus()
        self.router = router or RouterAgent()
        self.registry = registry or AgentRegistry(workspace_root=workspace_root)
        self.safety = SafetyGatekeeper(event_bus=self.bus, hitl_timeout=hitl_timeout)
        self.synthesizer = SynthesizerAgent()
        self.store = store
        self.semaphore = asyncio.Semaphore(max_concurrency)

    async def _run_single_task(
        self,
        run_id: str,
        task: TaskSpec,
        outcomes: Dict[str, AgentResult],
    ) -> AgentResult:
        agent = self.registry.resolve(task.intent)
        policy = self.safety.evaluate(task)

        if not policy.allowed:
            res = AgentResult(
                task_id=task.task_id,
                agent_name=agent.name,
                intent=task.intent,
                status="aborted",
                error=policy.reason,
                policy=policy,
            )
            await self.bus.emit("agent_finished", {"run_id": run_id, **res.to_dict()})
            return res

        if policy.requires_hitl:
            approved = await self.safety.request_confirmation(task, policy, run_id=run_id)
            if not approved:
                res = AgentResult(
                    task_id=task.task_id,
                    agent_name=agent.name,
                    intent=task.intent,
                    status="aborted",
                    error="HITL confirmation rejected or timed out",
                    policy=policy,
                )
                await self.bus.emit("agent_finished", {"run_id": run_id, **res.to_dict()})
                return res

        upstream = {
            dep_id: outcomes[dep_id].output
            for dep_id in task.depends_on
            if dep_id in outcomes and outcomes[dep_id].status == "success"
        }

        async with self.semaphore:
            await self.bus.emit(
                "agent_started",
                {"run_id": run_id, "task_id": task.task_id, "agent_name": agent.name, "intent": task.intent},
            )
            t0 = time.monotonic()
            try:
                output = await agent.execute(task, upstream)
                elapsed = int((time.monotonic() - t0) * 1000)
                res = AgentResult(
                    task_id=task.task_id,
                    agent_name=agent.name,
                    intent=task.intent,
                    status="success",
                    output=output,
                    duration_ms=elapsed,
                    policy=policy,
                )
            except Exception as exc:
                elapsed = int((time.monotonic() - t0) * 1000)
                res = AgentResult(
                    task_id=task.task_id,
                    agent_name=agent.name,
                    intent=task.intent,
                    status="failed",
                    error=str(exc),
                    duration_ms=elapsed,
                    policy=policy,
                )
            await self.bus.emit("agent_finished", {"run_id": run_id, **res.to_dict()})
            return res

    async def run(self, query: str) -> SwarmRun:
        run_start = time.monotonic()
        run_id = uuid.uuid4().hex[:8]
        tasks, backend = self.router.plan(query)

        await self.bus.emit(
            "run_started",
            {"run_id": run_id, "query": query, "router_backend": backend, "task_count": len(tasks)},
        )

        pending: Dict[str, TaskSpec] = {t.task_id: t for t in tasks}
        outcomes: Dict[str, AgentResult] = {}

        while pending:
            ready: List[TaskSpec] = []
            blocked: List[TaskSpec] = []

            for tid, spec in pending.items():
                if all(dep in outcomes for dep in spec.depends_on):
                    if any(outcomes[dep].status != "success" for dep in spec.depends_on):
                        blocked.append(spec)
                    else:
                        ready.append(spec)

            for spec in blocked:
                del pending[spec.task_id]
                agent = self.registry.resolve(spec.intent)
                outcomes[spec.task_id] = AgentResult(
                    task_id=spec.task_id,
                    agent_name=agent.name,
                    intent=spec.intent,
                    status="skipped",
                    error="Upstream dependency did not succeed",
                )
                await self.bus.emit("agent_finished", {"run_id": run_id, **outcomes[spec.task_id].to_dict()})

            if not ready:
                for tid, spec in list(pending.items()):
                    agent = self.registry.resolve(spec.intent)
                    outcomes[tid] = AgentResult(
                        task_id=tid,
                        agent_name=agent.name,
                        intent=spec.intent,
                        status="failed",
                        error="Cyclic or unresolved task dependency",
                    )
                pending.clear()
                break

            for spec in ready:
                del pending[spec.task_id]

            batch_results = await asyncio.gather(
                *(self._run_single_task(run_id, spec, outcomes) for spec in ready)
            )
            for res in batch_results:
                outcomes[res.task_id] = res

        ordered_results = [outcomes[t.task_id] for t in tasks]
        statuses = [r.status for r in ordered_results]
        if statuses and all(s == "success" for s in statuses):
            final_status = "success"
        elif any(s == "success" for s in statuses):
            final_status = "partial"
        else:
            final_status = "failed"

        synthesis = self.synthesizer.synthesize(query, ordered_results)
        total_ms = int((time.monotonic() - run_start) * 1000)

        swarm_run = SwarmRun(
            run_id=run_id,
            query=query,
            router_backend=backend,
            status=final_status,
            tasks=tasks,
            results=ordered_results,
            synthesis=synthesis,
            total_duration_ms=total_ms,
        )
        if self.store is not None:
            self.store.save_run(swarm_run.to_dict())

        await self.bus.emit("run_finished", {"run_id": run_id, "status": final_status, "total_duration_ms": total_ms})
        return swarm_run
