# echo-swarm

Local multi-agent **voice-to-action swarm** that unifies your sibling projects into one coordinated, safety-gated async runtime:

- **[taskdag-router](https://github.com/codeX1616/taskdag-router)** (PyTorch) → decomposes compound queries into parallel & sequential DAG plans
- **[sonicmood](https://github.com/codeX1616/sonicmood)** (TensorFlow) → music genre/mood lookup specialist agent
- **[core_echo_agent](https://github.com/codeX1616/core_echo_agent)** → voice/sandbox execution layer & dashboard concepts

The core orchestrator runs with **zero external dependencies** (pure Python stdlib `asyncio` + `sqlite3`) and gracefully upgrades when sibling services or FastAPI are available.

## Architecture

```text
User Query (CLI / API / voice transcript)
        │
        ▼
  RouterAgent (HTTP taskdag-router → local sibling → built-in DAG planner)
        │
        ▼
  EchoSwarm Orchestrator (asyncio.Semaphore + EventBus + SQLite RunStore)
        │
        ├── Wave 1 (parallel fan-out)
        │     ├── SystemStatusAgent
        │     ├── FileInspectorAgent (path-traversal guarded)
        │     ├── MusicMoodAgent (bridges sonicmood API / index)
        │     ├── SummarizerAgent / EmailDraftAgent / ResearchNoteAgent
        │     └── CommandAgent ──► SafetyGatekeeper (policy + per-task HITL)
        │
        ├── Wave 2 (receives upstream_results, skips on upstream failure)
        │     └── ...
        ▼
  SynthesizerAgent → concise final response + structured run trace
```

## Project Structure

```text
echo-swarm/
├── src/
│   ├── types.py           # Dataclasses: TaskSpec, AgentResult, SwarmRun, PolicyDecision
│   ├── bus.py             # Async pub/sub EventBus for live observability
│   ├── safety.py          # SafetyGatekeeper (risk policy + per-task HITL Future)
│   ├── router_adapter.py  # Adapter for taskdag-router (HTTP, local import, fallback)
│   ├── agents.py          # Specialist worker agents + AgentRegistry + Synthesizer
│   ├── store.py           # Thread-safe WAL SQLite RunStore
│   ├── orchestrator.py    # Async DAG executor with bounded concurrency
│   ├── cli.py             # Runnable CLI entry point
│   └── api.py             # Optional FastAPI server
└── tests/
    └── test_swarm.py      # Async unit & integration test suite
```

## Quickstart

### Run a multi-agent query from CLI (zero installs required)
```bash
python3 -m src.cli \
  --query "check system status and recommend calm music then summarize results"
```

### Run with auto-approved non-destructive demo or inspect policy blocks
```bash
python3 -m src.cli \
  --query "check system status and run git status then draft email to team"
```

### Run the optional FastAPI server
```bash
pip install -r requirements.txt
uvicorn src.api:app --host 127.0.0.1 --port 8030
curl -X POST http://127.0.0.1:8030/swarm/run \
  -H "Content-Type: application/json" \
  -d '{"query": "check system status and recommend calm music then summarize results"}'
```

### Connect sibling services (optional)
```bash
export TASKDAG_ROUTER_URL=http://127.0.0.1:8010
export SONICMOOD_URL=http://127.0.0.1:8020
```

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
