import argparse
import asyncio
import json

from .orchestrator import EchoSwarm
from .store import RunStore


def main():
    parser = argparse.ArgumentParser(description="Run echo-swarm multi-agent query")
    parser.add_argument("--query", required=True)
    parser.add_argument("--db", default=None, help="Optional SQLite path to persist run trace")
    parser.add_argument("--json", action="store_true", help="Print full JSON run payload")
    args = parser.parse_args()

    store = RunStore(args.db) if args.db else None
    swarm = EchoSwarm(store=store, hitl_timeout=0.5)
    try:
        result = asyncio.run(swarm.run(args.query))
        if args.json:
            print(json.dumps(result.to_dict(), indent=2))
        else:
            print(result.synthesis)
    finally:
        if store is not None:
            store.close()


if __name__ == "__main__":
    main()
