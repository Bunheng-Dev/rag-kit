"""Synchronize editable knowledge files into Qdrant with source-scoped pruning."""

import argparse
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import settings
from app.providers.datasource.knowledge_dir import KnowledgeDirectoryProvider
from app.services.embedder import embedder
from app.services.secret_scanner import SecretScanError
from app.services.vector_service import vector_service

BATCH_SIZE = 32
PRUNE_DELETE_THRESHOLD = 0.5
PRUNE_DELETE_BATCH_SIZE = 100
SYNC_SOURCE = "local:knowledge"


class PruneSafetyError(RuntimeError):
    pass


def load_documents() -> list[dict]:
    return KnowledgeDirectoryProvider().read_documents()


def point_ids(documents: list[dict]) -> set[str]:
    return {str(vector_service.point_id(item["id"])) for item in documents}


def sync_documents(documents: list[dict]) -> int:
    vector_service.ensure_collection()
    for start in range(0, len(documents), BATCH_SIZE):
        batch = documents[start:start + BATCH_SIZE]
        ids = [item["id"] for item in batch]
        texts = [item["text"] for item in batch]
        metadata = [{**item["metadata"], "sync_source": SYNC_SOURCE} for item in batch]
        vector_service.upsert_documents(ids, texts, embedder.embed_documents(texts), metadata)
        print(f"Synced {start + len(batch)}/{len(documents)} knowledge chunks.")
    return len(documents)


def prune_documents(documents: list[dict], *, dry_run=False, allow_empty=False, force=False) -> tuple[int, int]:
    if not documents and not allow_empty:
        raise PruneSafetyError("Knowledge directory produced 0 chunks; use --allow-empty-prune if intentional")
    current = point_ids(documents)
    existing = vector_service.list_point_ids({"sync_source": SYNC_SOURCE})
    stale = [point_id for point_id in existing if point_id not in current]
    if stale and len(stale) > len(existing) * PRUNE_DELETE_THRESHOLD and not force:
        raise PruneSafetyError(f"prune would delete {len(stale)} of {len(existing)} knowledge points; use --force")
    if dry_run:
        print(f"Prune dry-run: existing {len(existing)}, to_delete {len(stale)}")
    else:
        for start in range(0, len(stale), PRUNE_DELETE_BATCH_SIZE):
            vector_service.delete_points(stale[start:start + PRUNE_DELETE_BATCH_SIZE])
    return len(existing), len(stale)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-empty-prune", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.dry_run and not args.prune:
        parser.error("--dry-run requires --prune")
    try:
        documents = load_documents()
        if args.dry_run:
            prune_documents(documents, dry_run=True, allow_empty=args.allow_empty_prune, force=args.force)
            return 0
        if documents:
            sync_documents(documents)
        if args.prune:
            existing, stale = prune_documents(documents, allow_empty=args.allow_empty_prune, force=args.force)
            print(f"Prune summary: existing {existing}, deleted {stale}.")
        else:
            print(f"Synchronized {len(documents)} knowledge chunks into '{settings.QDRANT_COLLECTION}'.")
        return 0
    except (SecretScanError, PruneSafetyError, FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
    except Exception as exc:
        print(f"ERROR: knowledge synchronization failed ({type(exc).__name__}).", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
