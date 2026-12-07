import uuid
from pathlib import Path
from typing import Any

import faiss
import numpy as np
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


def get_index_path(collection_id: str, data_dir: Path | None = None) -> Path:
    """Return the FAISS index file path for a collection."""
    base = data_dir or DATA_DIR
    return base / f"docs_{collection_id}.faiss"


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


def _load_or_create_index(index_path: Path, dim: int) -> faiss.Index:
    if index_path.exists():
        return faiss.read_index(str(index_path))
    return faiss.IndexIDMap(faiss.IndexFlatIP(dim))


def ingest_pdf(
    collection_id: str,
    filename: str,
    file_bytes: bytes,
    data_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Save a PDF, chunk and embed its text, index in FAISS, and bump doc_version."""
    collection = get_collection(collection_id, db_path=db_path)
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

    insert_document(doc_id, collection_id, filename, db_path=db_path)

    chunks_added = 0
    if chunk_records:
        chunk_ids = insert_chunks(doc_id, chunk_records, db_path=db_path)
        vectors = embed_texts([c[0] for c in chunk_records])
        index_path = get_index_path(collection_id, data_dir=base_dir)
        index_path.parent.mkdir(parents=True, exist_ok=True)
        index = _load_or_create_index(index_path, vectors.shape[1])
        ids_array = np.asarray(chunk_ids, dtype=np.int64)
        index.add_with_ids(vectors, ids_array)
        faiss.write_index(index, str(index_path))
        chunks_added = len(chunk_ids)

    new_version = bump_doc_version(collection_id, db_path=db_path)
    return {
        "document_id": doc_id,
        "collection_id": collection_id,
        "filename": filename,
        "chunks_added": chunks_added,
        "doc_version": new_version,
    }
