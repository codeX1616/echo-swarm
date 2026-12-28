import asyncio
import json
import os
import platform
import re
import shutil
import sys
import urllib.request
from typing import Any, Callable, Dict, List

from .types import AgentResult, TaskSpec


_SAFE_READONLY_CMDS = {"git status", "pwd", "whoami", "uname -a", "date"}
_PATH_TOKEN_RE = re.compile(r"""((?:/|\./|~/)?[\w.\-/]+\.(?:md|py|txt|json|yaml|yml|csv|log))""")

_LOCAL_CATALOG = [
    {"track_id": "sm_01", "title": "Midnight Drift", "artist": "Echo Waves", "genre": "ambient", "mood": "calm"},
    {"track_id": "sm_02", "title": "Quiet Library", "artist": "Soft Tape", "genre": "classical", "mood": "focused"},
    {"track_id": "sm_03", "title": "Neon Pulse", "artist": "Kilo Hertz", "genre": "electronic", "mood": "energetic"},
    {"track_id": "sm_04", "title": "Rainy Window", "artist": "Blue Note Trio", "genre": "jazz", "mood": "melancholic"},
    {"track_id": "sm_05", "title": "Sunlit Road", "artist": "Coastline", "genre": "pop", "mood": "happy"},
    {"track_id": "sm_06", "title": "Iron Riff", "artist": "Obsidian", "genre": "metal", "mood": "dark"},
]


class BaseAgent:
    name: str = "base"
    intents: List[str] = []

    async def execute(self, task: TaskSpec, upstream: Dict[str, Any]) -> Any:
        raise NotImplementedError


class SystemStatusAgent(BaseAgent):
    name = "system_status_agent"
    intents = ["system_status"]

    async def execute(self, task: TaskSpec, upstream: Dict[str, Any]) -> Dict[str, Any]:
        disk = shutil.disk_usage(os.getcwd())
        return {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "cpu_count": os.cpu_count(),
            "disk_free_gb": round(disk.free / (1024 ** 3), 2),
            "disk_total_gb": round(disk.total / (1024 ** 3), 2),
            "cwd": os.getcwd(),
        }


class FileInspectorAgent(BaseAgent):
    name = "file_inspector_agent"
    intents = ["open_file"]

    def __init__(self, workspace_root: str | None = None):
        self.workspace_root = os.path.realpath(workspace_root or os.getcwd())

    async def execute(self, task: TaskSpec, upstream: Dict[str, Any]) -> Dict[str, Any]:
        match = _PATH_TOKEN_RE.search(task.query)
        rel_or_abs = task.parameters.get("file_path") or (match.group(1) if match else "README.md")
        target = os.path.realpath(os.path.join(self.workspace_root, str(rel_or_abs)))
        if os.path.commonpath([self.workspace_root, target]) != self.workspace_root:
            raise PermissionError(f"Path '{rel_or_abs}' escapes workspace root")
        if not os.path.isfile(target):
            raise FileNotFoundError(f"File not found: {rel_or_abs}")

        with open(target, "r", encoding="utf-8", errors="replace") as f:
            content = f.read(2000)
        return {
            "path": os.path.relpath(target, self.workspace_root),
            "preview_chars": len(content),
            "preview": content,
        }


class MusicMoodAgent(BaseAgent):
    name = "music_mood_agent"
    intents = ["music_mood"]

    def __init__(self, sonicmood_url: str | None = None):
        self.sonicmood_url = sonicmood_url or os.environ.get("SONICMOOD_URL")

    def _try_remote(self, mood: str | None) -> List[Dict[str, Any]] | None:
        if not self.sonicmood_url:
            return None
        try:
            url = self.sonicmood_url.rstrip("/") + "/tracks?limit=50"
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            tracks = data.get("tracks", [])
            if mood:
                tracks = [t for t in tracks if t.get("mood") == mood] or tracks
            return tracks[:5]
        except Exception:
            return None

    async def execute(self, task: TaskSpec, upstream: Dict[str, Any]) -> Dict[str, Any]:
        lowered = task.query.lower()
        target_mood = next(
            (m for m in ("calm", "energetic", "happy", "melancholic", "dark", "focused") if m in lowered),
            None,
        )
        remote = await asyncio.to_thread(self._try_remote, target_mood)
        if remote is not None:
            return {"source": "sonicmood-api", "mood": target_mood, "tracks": remote}

        matches = [t for t in _LOCAL_CATALOG if target_mood is None or t["mood"] == target_mood]
        return {
            "source": "local_catalog_fallback",
            "mood": target_mood or "any",
            "tracks": matches[:5],
        }


class SummarizerAgent(BaseAgent):
    name = "summarizer_agent"
    intents = ["summarize_text"]

    async def execute(self, task: TaskSpec, upstream: Dict[str, Any]) -> Dict[str, Any]:
        bullets = []
        for dep_id, dep_out in upstream.items():
            if isinstance(dep_out, dict):
                compact = ", ".join(f"{k}={str(v)[:60]}" for k, v in list(dep_out.items())[:4])
                bullets.append(f"[{dep_id}] {compact}")
            else:
                bullets.append(f"[{dep_id}] {str(dep_out)[:120]}")
        if not bullets:
            bullets.append(f"Summary requested for: {task.query}")
        return {"bullet_count": len(bullets), "highlights": bullets}


class EmailDraftAgent(BaseAgent):
    name = "email_draft_agent"
    intents = ["send_email"]

    async def execute(self, task: TaskSpec, upstream: Dict[str, Any]) -> Dict[str, Any]:
        recipient = "team"
        m = re.search(r"\bto\s+([a-z0-9._%+-@]+)", task.query, re.IGNORECASE)
        if m:
            recipient = m.group(1)
        body_lines = [f"- {dep_id}: {json.dumps(val)[:140]}" for dep_id, val in upstream.items()]
        body = "\n".join(body_lines) if body_lines else f"Draft note regarding: {task.query}"
        return {
            "mode": "draft_only",
            "to": recipient,
            "subject": f"Update: {task.query[:50]}",
            "body": body,
        }


class CommandAgent(BaseAgent):
    name = "command_agent"
    intents = ["run_command", "delete_file"]

    async def execute(self, task: TaskSpec, upstream: Dict[str, Any]) -> Dict[str, Any]:
        lowered = task.query.lower()
        matched_cmd = next((cmd for cmd in _SAFE_READONLY_CMDS if cmd in lowered), None)
        if matched_cmd is None:
            return {
                "executed": False,
                "reason": "Command not in read-only allowlist; returned dry-run plan.",
                "proposed": task.query,
            }
        argv = matched_cmd.split()
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
        return {
            "executed": True,
            "command": matched_cmd,
            "returncode": proc.returncode,
            "stdout": stdout.decode("utf-8", errors="replace").strip()[:1000],
            "stderr": stderr.decode("utf-8", errors="replace").strip()[:500],
        }


class ResearchNoteAgent(BaseAgent):
    name = "research_note_agent"
    intents = ["search_web", "research_note", "create_agent"]

    async def execute(self, task: TaskSpec, upstream: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "mode": "local_note",
            "topic": task.query,
            "upstream_refs": list(upstream.keys()),
            "note": f"Captured structured research task for '{task.query}' (connect web/LLM tool for live retrieval).",
        }


class SynthesizerAgent:
    """Combines parallel/wave sub-agent outcomes into one concise final response."""

    def synthesize(self, query: str, results: List[AgentResult]) -> str:
        ok = [r for r in results if r.status == "success"]
        failed = [r for r in results if r.status in {"failed", "aborted", "skipped"}]
        lines = [f"Query: {query}", f"Completed {len(ok)}/{len(results)} task(s)."]
        for r in results:
            if r.status == "success":
                preview = json.dumps(r.output)[:140]
                lines.append(f"  - [{r.task_id}] {r.agent_name}: OK ({r.duration_ms}ms) -> {preview}")
            else:
                lines.append(f"  - [{r.task_id}] {r.agent_name}: {r.status.upper()} ({r.error})")
        if failed:
            lines.append(f"Attention needed on {len(failed)} task(s).")
        return "\n".join(lines)


class AgentRegistry:
    def __init__(self, workspace_root: str | None = None):
        self._agents: Dict[str, BaseAgent] = {}
        self.register(SystemStatusAgent())
        self.register(FileInspectorAgent(workspace_root=workspace_root))
        self.register(MusicMoodAgent())
        self.register(SummarizerAgent())
        self.register(EmailDraftAgent())
        self.register(CommandAgent())
        self.register(ResearchNoteAgent())

    def register(self, agent: BaseAgent) -> None:
        for intent in agent.intents:
            self._agents[intent] = agent

    def resolve(self, intent: str) -> BaseAgent:
        return self._agents.get(intent, self._agents["research_note"])

    def list_agents(self) -> List[Dict[str, Any]]:
        seen = {}
        for intent, agent in self._agents.items():
            entry = seen.setdefault(agent.name, {"name": agent.name, "intents": []})
            entry["intents"].append(intent)
        return list(seen.values())
