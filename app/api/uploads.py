import hashlib
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
import fitz

from app.core.config import settings
from app.core.security import verify_chat_key
from app.services.chunking import chunk_pages
from app.services.embedder import embedder
from app.services.pdf_ingestion import extract_pdf_pages
from app.services.vector_service import vector_service

router = APIRouter(tags=["Documents"])


@router.post("/upload-pdf", dependencies=[Depends(verify_chat_key)])
async def upload_pdf(file: UploadFile = File(...), use_gemini: bool | None = None):
    use_gemini = settings.PDF_GEMINI_EXTRACTION if use_gemini is None else use_gemini
    filename = Path(file.filename or "").name
    if not filename.lower().endswith(".pdf") or file.content_type not in {"application/pdf", "application/octet-stream", None}:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Only PDF files are accepted")
    data = await file.read(settings.PDF_MAX_UPLOAD_BYTES + 1)
    if len(data) > settings.PDF_MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "PDF exceeds the 15 MB upload limit")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Uploaded file is not a valid PDF")
    try:
        with fitz.open(stream=data, filetype="pdf") as document:
            total_pages = len(document)
        pages = extract_pdf_pages(data, use_gemini=use_gemini)
    except Exception as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Could not extract PDF text: {type(exc).__name__}") from exc
    if not pages or not any(page.strip() for page in pages):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "No extractable text found. Scanned PDFs need Gemini extraction (use_gemini=true).")
    chunks = chunk_pages(pages, settings.PDF_CHUNK_SIZE, settings.PDF_CHUNK_OVERLAP)
    if not chunks:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "PDF contains no indexable text")
    document_id = hashlib.sha256(filename.casefold().encode("utf-8")).hexdigest()[:24]
    try:
        vector_service.ensure_collection()
        texts = [item[2] for item in chunks]
        vectors = embedder.embed_documents(texts)
        ids = [f"pdf:{document_id}:{page}:{index}" for page, index, _ in chunks]
        metadata = [{"source_type": "pdf", "filename": filename, "page_number": page,
                     "chunk_index": index, "document_id": document_id} for page, index, _ in chunks]
        vector_service.delete_by_filter({"source_type": "pdf", "filename": filename})
        vector_service.upsert_documents(ids, texts, vectors, metadata)
    except Exception as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"PDF indexing failed ({type(exc).__name__})") from exc
    return {"document_id": document_id, "filename": filename, "total_pages": total_pages, "chunks_indexed": len(chunks)}
