import re
from collections.abc import Mapping
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.core.config import settings
from app.services.secret_scanner import SecretScanError, guard_documents, print_scan_summary
from .base import DataSourceProvider


_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class PostgresDataSourceProvider(DataSourceProvider):
    def connect(self) -> psycopg.Connection:
        return psycopg.connect(
            host=settings.POSTGRES_HOST, port=settings.POSTGRES_PORT,
            user=settings.POSTGRES_USER, password=settings.POSTGRES_PASSWORD,
            dbname=settings.POSTGRES_DATABASE, connect_timeout=settings.POSTGRES_CONNECT_TIMEOUT,
            row_factory=dict_row,
        )

    @staticmethod
    def _identifier(value: str, label: str) -> str:
        if not _IDENTIFIER_RE.fullmatch(value):
            raise ValueError(f"{label} must be a simple SQL identifier")
        return '"' + value + '"'

    def read_documents(self, connection: psycopg.Connection | None = None) -> list[tuple[str, str, dict[str, Any]]]:
        owned = connection is None
        connection = connection or self.connect()
        try:
            table = self._identifier(settings.POSTGRES_DOCUMENT_TABLE, "POSTGRES_DOCUMENT_TABLE")
            id_col = self._identifier(settings.POSTGRES_DOCUMENT_ID_COLUMN, "POSTGRES_DOCUMENT_ID_COLUMN")
            text_col = self._identifier(settings.POSTGRES_DOCUMENT_TEXT_COLUMN, "POSTGRES_DOCUMENT_TEXT_COLUMN")
            columns = [self._identifier(c.strip(), "POSTGRES_DOCUMENT_METADATA_COLUMNS")
                       for c in settings.POSTGRES_DOCUMENT_METADATA_COLUMNS.split(",") if c.strip()]
            blocked = settings.secret_scan_blocked_columns
            if settings.POSTGRES_DOCUMENT_ID_COLUMN.lower() in blocked or settings.POSTGRES_DOCUMENT_TEXT_COLUMN.lower() in blocked:
                raise ValueError("POSTGRES_DOCUMENT_ID_COLUMN and POSTGRES_DOCUMENT_TEXT_COLUMN must not be blocked columns")
            original_columns = [c.strip() for c in settings.POSTGRES_DOCUMENT_METADATA_COLUMNS.split(",") if c.strip()]
            columns = [quoted for quoted, raw in zip(columns, original_columns) if raw.lower() not in blocked]
            selected = ", ".join(dict.fromkeys([id_col, text_col, *columns]))
            with connection.cursor() as cursor:
                cursor.execute(f"SELECT {selected} FROM {table}")
                rows = cursor.fetchall()
            documents = []
            for row in rows:
                if not isinstance(row, Mapping):
                    raise ValueError("PostgreSQL datasource must return mapping rows")
                doc_id, text = row.get(settings.POSTGRES_DOCUMENT_ID_COLUMN), str(row.get(settings.POSTGRES_DOCUMENT_TEXT_COLUMN) or "").strip()
                if doc_id is not None and text:
                    metadata = {raw: row.get(raw) for raw in original_columns if raw.lower() not in blocked and row.get(raw) is not None}
                    documents.append((str(doc_id), text, metadata))
            try:
                guarded, summaries = guard_documents(documents)
            except SecretScanError as exc:
                print_scan_summary(exc.summaries)
                raise
            print_scan_summary(summaries)
            return guarded
        finally:
            if owned:
                connection.close()
