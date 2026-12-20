"""Read editable local knowledge files as stable, searchable chunks."""

import json
import re
from pathlib import Path
from typing import Any

from app.core.config import PROJECT_ROOT, settings
from app.services.secret_scanner import SecretScanError, guard_documents, print_scan_summary
from .base import DataSourceProvider


HEADING = re.compile(r"(?m)^#{2,3} +.+$")
MAX_CHARS = 1100
OVERLAP = 120


def _chunks(content: str) -> list[str]:
    """Keep heading sections together, then split long sections at paragraphs."""
    positions = [match.start() for match in HEADING.finditer(content)]
    boundaries = [0, *positions, len(content)]
    sections = [content[start:end].strip() for start, end in zip(boundaries, boundaries[1:]) if content[start:end].strip()]
    chunks: list[str] = []
    for section in sections:
        if len(section) <= MAX_CHARS:
            chunks.append(section)
            continue
        paragraphs = re.split(r"\n\s*\n", section)
        current = ""
        for paragraph in paragraphs:
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            if current and len(current) + len(paragraph) + 2 > MAX_CHARS:
                chunks.append(current)
                current = current[-OVERLAP:].strip() + "\n\n" if current else ""
            while len(paragraph) > MAX_CHARS - len(current):
                room = MAX_CHARS - len(current)
                if room <= OVERLAP:
                    chunks.append(current.strip())
                    current = current[-OVERLAP:].strip() + "\n\n"
                    room = MAX_CHARS - len(current)
                cut = paragraph.rfind(" ", 0, room)
                if cut < room // 2:
                    cut = room
                current += paragraph[:cut].strip()
                chunks.append(current.strip())
                current = current[-OVERLAP:].strip() + "\n\n"
                paragraph = paragraph[cut:].strip()
            current += paragraph if not current else "\n\n" + paragraph
        if current.strip():
            chunks.append(current.strip())
    return chunks


class KnowledgeDirectoryProvider(DataSourceProvider):
    def __init__(self, path: Path | None = None) -> None:
        configured = Path(settings.KNOWLEDGE_DIR_PATH)
        self.path = path or (configured if configured.is_absolute() else PROJECT_ROOT / configured)

    def connect(self) -> "KnowledgeDirectoryProvider":
        return self

    def read_documents(self) -> list[dict[str, Any]]:
        if not self.path.is_dir():
            raise FileNotFoundError(f"Knowledge directory not found: {self.path}")
        records: list[tuple[str, str, dict[str, Any]]] = []
        for path in sorted(self.path.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".md", ".txt", ".json"}:
                continue
            relative = path.relative_to(self.path).as_posix()
            content = path.read_text(encoding="utf-8")
            if path.suffix.lower() == ".json":
                try:
                    content = json.dumps(json.loads(content), ensure_ascii=False, indent=2)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid JSON knowledge file: {relative}: {exc}") from exc
            for index, chunk in enumerate(_chunks(content)):
                records.append((f"knowledge:{relative}:{index}", chunk, {"source_path": relative, "file_type": path.suffix.lower().lstrip(".")}))
        try:
            guarded, summaries = guard_documents(records)
        except SecretScanError as exc:
            print_scan_summary(exc.summaries)
            raise
        print_scan_summary(summaries)
        return [{"id": source_id, "text": text, "metadata": metadata} for source_id, text, metadata in guarded]
