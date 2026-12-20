from scripts import sync_postgres_to_qdrant as sync_script
import pytest

from app.core.config import settings
from app.providers.datasource.postgres import PostgresDatasourceProvider
from app.providers.factory import get_datasource_provider
from app.services.secret_scanner import SecretScanError
from app.providers.datasource import postgres as postgres_module
from app.providers.vectordb.qdrant import QdrantVectorDBProvider


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows
        self.query = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query):
        self.query = query

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, rows):
        self.cursor_instance = FakeCursor(rows)

    def cursor(self):
        return self.cursor_instance

    def close(self):
        self.closed = True


def test_postgres_rows_become_documents_without_real_database(monkeypatch) -> None:
    monkeypatch.setattr(sync_script.settings, "POSTGRES_DOCUMENT_TABLE", "knowledge")
    monkeypatch.setattr(sync_script.settings, "POSTGRES_DOCUMENT_ID_COLUMN", "doc_id")
    monkeypatch.setattr(sync_script.settings, "POSTGRES_DOCUMENT_TEXT_COLUMN", "body")
    monkeypatch.setattr(sync_script.settings, "POSTGRES_DOCUMENT_METADATA_COLUMNS", "kind,score")

    connection = FakeConnection(
        [
            {"doc_id": "a", "body": "First document", "kind": "faq", "score": 3},
            {"doc_id": "b", "body": "", "kind": "ignored", "score": 0},
        ]
    )

    documents = sync_script.load_documents(connection)

    assert documents == [("a", "Kind: faq\nScore: 3\nDescription: First document", {"kind": "faq", "score": 3})]
    assert connection.cursor_instance.query == 'SELECT "doc_id", "body", "kind", "score" FROM "knowledge";'


def test_blocked_columns_are_excluded_before_select(monkeypatch) -> None:
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_TABLE", "documents")
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_ID_COLUMN", "id")
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_TEXT_COLUMN", "text")
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_METADATA_COLUMNS", "category,password,TOKEN")
    connection = FakeConnection([{"id": 1, "text": "safe", "category": "faq", "password": "hidden"}])

    assert PostgresDatasourceProvider().read_documents(connection) == [("1", "Category: faq\nDescription: safe", {"category": "faq"})]
    assert connection.cursor_instance.query == 'SELECT "id", "text", "category" FROM "documents";'


def test_blocked_document_column_is_rejected_before_select(monkeypatch) -> None:
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_ID_COLUMN", "password")
    connection = FakeConnection([])
    with pytest.raises(ValueError, match="must not be blocked columns"):
        PostgresDatasourceProvider().read_documents(connection)
    assert connection.cursor_instance.query is None


@pytest.mark.parametrize("bad_table", ["documents; DROP TABLE users", "public.documents", 'a"b'])
def test_invalid_identifier_is_rejected_before_select(monkeypatch, bad_table) -> None:
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_TABLE", bad_table)
    connection = FakeConnection([])
    with pytest.raises(ValueError, match="simple SQL identifier"):
        PostgresDatasourceProvider().read_documents(connection)
    assert connection.cursor_instance.query is None


@pytest.mark.parametrize("mode", ["block", "redact", "off"])
def test_secret_scan_modes(monkeypatch, mode) -> None:
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_TABLE", "documents")
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_ID_COLUMN", "id")
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_TEXT_COLUMN", "text")
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_METADATA_COLUMNS", "note")
    monkeypatch.setattr(settings, "SECRET_SCAN_MODE", mode)
    secret = "password=supersecret"
    connection = FakeConnection([{"id": "a", "text": secret, "note": secret}])
    if mode == "block":
        with pytest.raises(SecretScanError):
            PostgresDatasourceProvider().read_documents(connection)
    else:
        document = PostgresDatasourceProvider().read_documents(connection)[0]
        assert (secret in str(document)) is (mode == "off")


@pytest.mark.parametrize("name", ["postgres", "postgresql"])
def test_factory_aliases(monkeypatch, name) -> None:
    monkeypatch.setattr(settings, "DATASOURCE", name)
    get_datasource_provider.cache_clear()
    try:
        assert isinstance(get_datasource_provider(), PostgresDatasourceProvider)
    finally:
        get_datasource_provider.cache_clear()


def test_connection_uses_configured_postgres_settings(monkeypatch) -> None:
    captured = {}
    connection = FakeConnection([])
    monkeypatch.setattr(settings, "POSTGRES_HOST", "db.local")
    monkeypatch.setattr(settings, "POSTGRES_PORT", 5433)
    monkeypatch.setattr(settings, "POSTGRES_USER", "reader")
    monkeypatch.setattr(settings, "POSTGRES_PASSWORD", "example")
    monkeypatch.setattr(settings, "POSTGRES_DATABASE", "docs")
    monkeypatch.setattr(settings, "POSTGRES_SSLMODE", "verify-full")
    monkeypatch.setattr(settings, "POSTGRES_CONNECT_TIMEOUT", 7)
    monkeypatch.setattr(postgres_module.psycopg, "connect", lambda **kwargs: captured.update(kwargs) or connection)

    assert PostgresDatasourceProvider().connect() is connection
    assert captured == {
        "host": "db.local", "port": 5433, "user": "reader", "password": "example",
        "database": "docs", "sslmode": "verify-full",
        "row_factory": postgres_module.dict_row, "connect_timeout": 7,
    }


def test_project_fields_are_searchable_and_returned(monkeypatch) -> None:
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_TABLE", "projects")
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_ID_COLUMN", "id")
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_TEXT_COLUMN", "description")
    monkeypatch.setattr(settings, "POSTGRES_DOCUMENT_METADATA_COLUMNS", "title,tech_stack,live_url,github_url")
    row = {"id": 7, "description": "A search app", "title": "Portfolio Search", "tech_stack": "Python, Qdrant", "live_url": "https://example.org", "github_url": "https://github.com/example/project"}
    document_id, text, metadata = PostgresDatasourceProvider().read_documents(FakeConnection([row]))[0]
    assert document_id == "7"
    assert "Portfolio Search" in text and "Python, Qdrant" in text
    assert "https://example.org" in text and "https://github.com/example/project" in text
    assert metadata == {key: row[key] for key in ("title", "tech_stack", "live_url", "github_url")}


class FakeSyncStore:
    def __init__(
        self,
        existing_ids: list[str],
        *,
        other_source_ids: list[str] | None = None,
        fail_upsert: bool = False,
    ) -> None:
        self.existing_ids = existing_ids
        self.other_source_ids = other_source_ids or []
        self.all_ids = [*existing_ids, *self.other_source_ids]
        self.fail_upsert = fail_upsert
        self.deleted: list[list[str]] = []
        self.upserts: list[tuple[list[str], list[dict]]] = []
        self.filters: list[dict] = []

    @staticmethod
    def point_id(document_id: str | int) -> str:
        return f"point-{document_id}"

    def ensure_collection(self) -> None:
        return None

    def upsert_documents(self, ids, documents, embeddings, metadatas=None) -> None:
        if self.fail_upsert:
            raise RuntimeError("fake upsert failed")
        self.upserts.append((list(ids), list(metadatas or [])))

    def list_point_ids(self, where=None) -> list[str]:
        self.filters.append(dict(where or {}))
        if where == {"sync_source": "postgres:knowledge"}:
            return list(self.existing_ids)
        return list(self.all_ids)

    def delete_points(self, point_ids) -> None:
        self.deleted.append(list(point_ids))


class FakeConnectionForMain:
    def close(self) -> None:
        return None


def configure_sync_main(monkeypatch, documents, store: FakeSyncStore) -> None:
    monkeypatch.setattr(sync_script.settings, "DATASOURCE", "postgres")
    monkeypatch.setattr(sync_script.settings, "POSTGRES_DOCUMENT_TABLE", "knowledge")
    monkeypatch.setattr(sync_script.settings, "QDRANT_COLLECTION", "rag_documents")
    monkeypatch.setattr(sync_script, "get_db_connection", lambda: FakeConnectionForMain())
    monkeypatch.setattr(sync_script, "load_documents", lambda connection: documents)
    monkeypatch.setattr(sync_script, "vector_service", store)
    monkeypatch.setattr(sync_script.embedder, "embed_documents", lambda texts: [[0.0] for _ in texts])


def test_prune_deletes_only_missing_scoped_ids(monkeypatch) -> None:
    store = FakeSyncStore(["point-postgres:knowledge:a", "point-postgres:knowledge:b", "point-stale"])
    documents = [("a", "A", {"kind": "faq"}), ("b", "B", {"kind": "faq"})]
    configure_sync_main(monkeypatch, documents, store)

    assert sync_script.main(["--prune"]) == 0
    assert store.deleted == [["point-stale"]]
    assert store.filters == [{"sync_source": "postgres:knowledge"}]
    assert store.upserts[0][0] == ["postgres:knowledge:a", "postgres:knowledge:b"]
    assert store.upserts[0][1] == [
        {"kind": "faq", "sync_source": "postgres:knowledge"},
        {"kind": "faq", "sync_source": "postgres:knowledge"},
    ]


def test_prune_dry_run_deletes_nothing(monkeypatch) -> None:
    store = FakeSyncStore(["point-postgres:knowledge:a", "point-stale"])
    documents = [("a", "A", {})]
    configure_sync_main(monkeypatch, documents, store)
    monkeypatch.setattr(sync_script.embedder, "embed_documents", lambda texts: (_ for _ in ()).throw(AssertionError()))

    assert sync_script.main(["--prune", "--dry-run"]) == 0
    assert store.deleted == []
    assert store.upserts == []


def test_empty_postgres_aborts_without_deleting_and_allow_empty_overrides(monkeypatch) -> None:
    store = FakeSyncStore(["point-stale"])
    configure_sync_main(monkeypatch, [], store)

    assert sync_script.main(["--prune"]) == 1
    assert store.deleted == []
    assert sync_script.main(["--prune", "--allow-empty-prune", "--force"]) == 0
    assert store.deleted == [["point-stale"]]


def test_prune_threshold_requires_force(monkeypatch) -> None:
    store = FakeSyncStore(["point-postgres:knowledge:a", "point-stale-1", "point-stale-2"])
    documents = [("a", "A", {})]
    configure_sync_main(monkeypatch, documents, store)

    assert sync_script.main(["--prune"]) == 1
    assert store.deleted == []
    assert sync_script.main(["--prune", "--force"]) == 0
    assert store.deleted == [["point-stale-1", "point-stale-2"]]


def test_points_from_other_sources_are_not_deleted(monkeypatch) -> None:
    store = FakeSyncStore(["point-postgres:knowledge:a"], other_source_ids=["json-point-stale"])
    documents = [("a", "A", {})]
    configure_sync_main(monkeypatch, documents, store)

    assert sync_script.main(["--prune"]) == 0
    assert store.deleted == []
    assert store.filters == [{"sync_source": "postgres:knowledge"}]


def test_prune_is_skipped_if_upsert_fails(monkeypatch) -> None:
    store = FakeSyncStore(["point-stale"], fail_upsert=True)
    configure_sync_main(monkeypatch, [("a", "A", {})], store)

    assert sync_script.main(["--prune"]) == 1
    assert store.filters == []
    assert store.deleted == []


