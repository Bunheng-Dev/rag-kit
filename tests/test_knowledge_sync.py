import json

import pytest

from app.core.config import settings
from app.providers.datasource.knowledge_dir import KnowledgeDirectoryProvider
from app.providers.factory import get_datasource_provider
from app.services.secret_scanner import SecretScanError
from scripts import sync_all, sync_knowledge_to_qdrant as sync


def test_reads_nested_files_with_stable_chunk_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SECRET_SCAN_MODE", "block")
    nested = tmp_path / "nested"
    nested.mkdir()
    (tmp_path / "about.md").write_text("## About\nFirst bio.\n\n### Work\nProject details.", encoding="utf-8")
    (nested / "skills.txt").write_text("Python and Qdrant", encoding="utf-8")
    (nested / "faq.json").write_text(json.dumps({"question": "How?", "answer": "Email me."}), encoding="utf-8")
    provider = KnowledgeDirectoryProvider(tmp_path)
    first = provider.read_documents()
    assert first == provider.read_documents()
    assert {item["id"] for item in first} == {"knowledge:about.md:0", "knowledge:about.md:1", "knowledge:nested/skills.txt:0", "knowledge:nested/faq.json:0"}
    assert next(item for item in first if item["id"] == "knowledge:nested/faq.json:0")["metadata"]["source_path"] == "nested/faq.json"


def test_long_text_is_chunked_with_overlap(tmp_path):
    (tmp_path / "long.md").write_text("## Notes\n" + ("A detailed sentence about projects. " * 120), encoding="utf-8")
    chunks = KnowledgeDirectoryProvider(tmp_path).read_documents()
    assert len(chunks) > 2
    assert all(len(item["text"]) <= 1100 for item in chunks)
    assert all(item["id"] == f"knowledge:long.md:{index}" for index, item in enumerate(chunks))
    assert chunks[0]["text"][-80:] in chunks[1]["text"]


@pytest.mark.parametrize("mode", ["block", "redact", "off"])
def test_secret_scan_applies_to_knowledge_files(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(settings, "SECRET_SCAN_MODE", mode)
    (tmp_path / "bio.txt").write_text("password=supersecret", encoding="utf-8")
    if mode == "block":
        with pytest.raises(SecretScanError):
            KnowledgeDirectoryProvider(tmp_path).read_documents()
    else:
        text = KnowledgeDirectoryProvider(tmp_path).read_documents()[0]["text"]
        assert ("supersecret" in text) is (mode == "off")


def test_factory_registration(monkeypatch):
    monkeypatch.setattr(settings, "DATASOURCE", "knowledge_dir")
    get_datasource_provider.cache_clear()
    try:
        assert isinstance(get_datasource_provider(), KnowledgeDirectoryProvider)
    finally:
        get_datasource_provider.cache_clear()


def test_knowledge_prune_only_uses_local_scope(monkeypatch):
    class Store:
        def __init__(self):
            self.deleted = []
            self.filters = []
            self.upserts = []

        def point_id(self, value):
            return f"point-{value}"

        def ensure_collection(self):
            pass

        def upsert_documents(self, ids, texts, vectors, metadatas):
            self.upserts.append((ids, metadatas))

        def list_point_ids(self, where):
            self.filters.append(where)
            return ["point-knowledge:about.md:0", "point-stale"]

        def delete_points(self, ids):
            self.deleted.extend(ids)

    store = Store()
    monkeypatch.setattr(sync, "vector_service", store)
    monkeypatch.setattr(sync, "load_documents", lambda: [{"id": "knowledge:about.md:0", "text": "Bio", "metadata": {}}])
    monkeypatch.setattr(sync.embedder, "embed_documents", lambda texts: [[0.0] for _ in texts])
    assert sync.main(["--prune"]) == 0
    assert store.filters == [{"sync_source": "local:knowledge"}]
    assert store.deleted == ["point-stale"]
    assert store.upserts[0][1] == [{"sync_source": "local:knowledge"}]


def test_combined_runner_runs_both_after_failed_postgres(monkeypatch):
    called = []
    monkeypatch.setattr(sync_all.sync_postgres_to_qdrant, "main", lambda flags: called.append("postgres") or 1)
    monkeypatch.setattr(sync_all.sync_knowledge_to_qdrant, "main", lambda flags: called.append("knowledge") or 0)
    assert sync_all.main(["--prune"]) == 1
    assert called == ["postgres", "knowledge"]
