import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


class RunStore:
    """Thread-safe WAL SQLite store for swarm runs and task results."""

    def __init__(self, db_path: str = "echo_swarm.db"):
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA busy_timeout=5000;")
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS swarm_runs (
                    run_id TEXT PRIMARY KEY,
                    query TEXT,
                    router_backend TEXT,
                    status TEXT,
                    payload_json TEXT,
                    created_at TEXT
                )
                """
            )
            self.conn.commit()

    def save_run(self, run_dict: Dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO swarm_runs (
                    run_id, query, router_backend, status, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run_dict["run_id"],
                    run_dict["query"],
                    run_dict["router_backend"],
                    run_dict["status"],
                    json.dumps(run_dict),
                    now,
                ),
            )
            self.conn.commit()

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self.conn.execute(
                "SELECT payload_json FROM swarm_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def list_runs(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT payload_json FROM swarm_runs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def close(self) -> None:
        with self._lock:
            self.conn.close()
