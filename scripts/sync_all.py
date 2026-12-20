"""Synchronize PostgreSQL projects and local knowledge sequentially."""

import argparse
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import sync_knowledge_to_qdrant, sync_postgres_to_qdrant


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-empty-prune", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    flags = [name for name, active in (("--prune", args.prune), ("--dry-run", args.dry_run), ("--allow-empty-prune", args.allow_empty_prune), ("--force", args.force)) if active]
    postgres_result = sync_postgres_to_qdrant.main(flags)
    knowledge_result = sync_knowledge_to_qdrant.main(flags)
    return 0 if postgres_result == knowledge_result == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
