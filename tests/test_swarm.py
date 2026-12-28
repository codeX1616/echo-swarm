import asyncio
import os
import tempfile
import time
import unittest

from src.agents import AgentRegistry, BaseAgent
from src.orchestrator import EchoSwarm
from src.store import RunStore
from src.types import TaskSpec


class SlowAgent(BaseAgent):
    name = "slow_test_agent"
    intents = ["research_note"]

    async def execute(self, task: TaskSpec, upstream):
        await asyncio.sleep(0.25)
        return {"echo": task.query, "upstream_keys": sorted(upstream.keys())}


class TestEchoSwarm(unittest.IsolatedAsyncioTestCase):
    async def test_parallel_and_sequential_dag(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunStore(os.path.join(tmp, "swarm.db"))
            swarm = EchoSwarm(workspace_root=tmp, store=store, hitl_timeout=0.2)
            res = await swarm.run("check system status and recommend calm music then summarize results")
            self.assertEqual(res.status, "success")
            self.assertEqual(len(res.results), 3)
            self.assertEqual(res.results[0].agent_name, "system_status_agent")
            self.assertEqual(res.results[1].agent_name, "music_mood_agent")
            self.assertEqual(res.results[2].agent_name, "summarizer_agent")
            self.assertEqual(res.results[2].output["bullet_count"], 2)
            self.assertIsNotNone(store.get_run(res.run_id))
            store.close()

    async def test_true_parallel_execution(self):
        registry = AgentRegistry()
        registry.register(SlowAgent())
        swarm = EchoSwarm(registry=registry, max_concurrency=4)
        t0 = time.monotonic()
        res = await swarm.run("alpha note and beta note and gamma note")
        elapsed = time.monotonic() - t0
        self.assertEqual(res.status, "success")
        self.assertEqual(len(res.results), 3)
        self.assertLess(elapsed, 0.65)

    async def test_safety_denylist_and_skip_downstream(self):
        swarm = EchoSwarm(hitl_timeout=0.1)
        res = await swarm.run("run sudo rm -rf / then email team")
        self.assertEqual(res.status, "failed")
        self.assertEqual(res.results[0].status, "aborted")
        self.assertEqual(res.results[1].status, "skipped")

    async def test_hitl_approval_flow(self):
        swarm = EchoSwarm(hitl_timeout=1.0)
        run_task = asyncio.create_task(swarm.run("delete temp cache"))
        for _ in range(50):
            pending = swarm.safety.list_pending()
            if pending:
                swarm.safety.resolve(pending[0]["task_id"], True)
                break
            await asyncio.sleep(0.01)
        res = await run_task
        self.assertEqual(res.status, "success")
        self.assertTrue(res.results[0].policy.requires_hitl)

    async def test_path_traversal_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            swarm = EchoSwarm(workspace_root=tmp, hitl_timeout=0.1)
            res = await swarm.run("open file ../../etc/passwd")
            self.assertEqual(res.results[0].status, "failed")


if __name__ == "__main__":
    unittest.main()
