from pathlib import Path
from typing import Any
import uuid

from pypdf import PdfReader

from app.config import config
from app.db import (
    DATA_DIR,
    bump_doc_version,
    get_collection,
    insert_chunks,
    insert_document,
)
from app.embeddings import embed_texts


def extract_pages(pdf_path: Path) -> list[tuple[int, str]]:
    """Extract (1-based page number, text) pairs from a PDF."""
    reader = PdfReader(str(pdf_path))
    pages: list[tuple[int, str]] = []
    for idx, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append((idx, text))
    return pages


def chunk_text(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Split text into overlapping word chunks."""
    words = text.split()
    if not words:
        return []
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    step = max(1, chunk_size - max(0, chunk_overlap))
    chunks: list[str] = []
    for start in range(0, len(words), step):
        chunk = " ".join(words[start : start + chunk_size])
        if chunk:
            chunks.append(chunk)
        if start + chunk_size >= len(words):
            break
    return chunks


def ingest_pdf(
    collection_id: str,
    filename: str,
    file_bytes: bytes,
    data_dir: Path | None = None,
    tenant_id: str = "default",
    classification: str = "internal",
    allowed_roles: list[str] | None = None,
) -> dict[str, Any]:
    """Save a PDF, chunk and embed its text, store in Postgres + pgvector, and bump doc_version."""
    collection = get_collection(collection_id)
    if collection is None:
        raise ValueError(f"Collection not found: {collection_id}")

    base_dir = data_dir or DATA_DIR
    doc_id = uuid.uuid4().hex[:12]
    upload_dir = base_dir / "uploads" / collection_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = upload_dir / f"{doc_id}_{Path(filename).name}"
    pdf_path.write_bytes(file_bytes)

    pages = extract_pages(pdf_path)
    chunk_size = int(config["chunk_size"])
    chunk_overlap = int(config["chunk_overlap"])

    chunk_records: list[tuple[str, int]] = []
    for page_num, page_text in pages:
        for chunk in chunk_text(page_text, chunk_size, chunk_overlap):
            chunk_records.append((chunk, page_num))

    insert_document(
        doc_id=doc_id,
        collection_id=collection_id,
        filename=filename,
        tenant_id=tenant_id,
        classification=classification,
        allowed_roles=allowed_roles,
    )

    chunks_added = 0
    if chunk_records:
        vectors = embed_texts([c[0] for c in chunk_records])
        chunk_rows = [
            (text, page, vectors[i])
            for i, (text, page) in enumerate(chunk_records)
        ]
        insert_chunks(
            document_id=doc_id,
            chunks=chunk_rows,
            tenant_id=tenant_id,
            allowed_roles=allowed_roles,
        )
        chunks_added = len(chunk_rows)

    new_version = bump_doc_version(collection_id)
    return {
        "document_id": doc_id,
        "collection_id": collection_id,
        "filename": filename,
        "chunks_added": chunks_added,
        "doc_version": new_version,
    }
