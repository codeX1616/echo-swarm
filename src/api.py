import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .orchestrator import EchoSwarm
from .store import RunStore


app = FastAPI(title="echo-swarm Multi-Agent API")
_store = RunStore(os.environ.get("ECHO_SWARM_DB", "echo_swarm.db"))
_swarm = EchoSwarm(store=_store)


class SwarmQueryRequest(BaseModel):
    query: str


class HITLDecisionRequest(BaseModel):
    approved: bool


@app.get("/health")
def health():
    return {"status": "ok", "pending_hitl": len(_swarm.safety.list_pending())}


@app.get("/agents")
def list_agents():
    return {"agents": _swarm.registry.list_agents()}


@app.post("/swarm/run")
async def run_swarm(req: SwarmQueryRequest):
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="Query must not be empty")
    result = await _swarm.run(req.query)
    return result.to_dict()


@app.get("/swarm/runs")
def list_runs(limit: int = 20):
    return {"runs": _store.list_runs(limit=limit)}


@app.get("/swarm/runs/{run_id}")
def get_run(run_id: str):
    run = _store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@app.get("/hitl/pending")
def list_pending_hitl():
    return {"pending": _swarm.safety.list_pending()}


@app.post("/hitl/{task_id}")
def resolve_hitl(task_id: str, body: HITLDecisionRequest):
    if not _swarm.safety.resolve(task_id, body.approved):
        raise HTTPException(status_code=404, detail="No pending confirmation for task_id")
    return {"task_id": task_id, "approved": body.approved}
