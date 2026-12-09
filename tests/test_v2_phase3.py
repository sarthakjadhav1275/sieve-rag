from app.db import create_collection, get_conn
from app.ingest import ingest_pdf
from tests.test_phase1 import _make_pdf_bytes


def test_rls_blocks_buggy_unfiltered_query_across_tenants(tmp_path):
    create_collection("acme_col", tenant_id="acme")
    create_collection("globex_col", tenant_id="globex")

    ingest_pdf(
        collection_id="acme_col",
        filename="acme.pdf",
        file_bytes=_make_pdf_bytes("Acme internal roadmap."),
        data_dir=tmp_path,
        tenant_id="acme",
    )
    ingest_pdf(
        collection_id="globex_col",
        filename="globex.pdf",
        file_bytes=_make_pdf_bytes("Globex internal roadmap."),
        data_dir=tmp_path,
        tenant_id="globex",
    )

    # Deliberately buggy query: SELECT * FROM chunks with NO WHERE clause
    with get_conn(tenant_id="acme") as conn:
        acme_rows = conn.execute("SELECT id, tenant_id, text FROM chunks").fetchall()
    assert len(acme_rows) == 1
    assert all(r["tenant_id"] == "acme" for r in acme_rows)

    with get_conn(tenant_id="globex") as conn:
        globex_rows = conn.execute("SELECT id, tenant_id, text FROM chunks").fetchall()
    assert len(globex_rows) == 1
    assert all(r["tenant_id"] == "globex" for r in globex_rows)

    # With no tenant set (as_app_user=True), RLS must return ZERO rows
    with get_conn(as_app_user=True) as conn:
        empty_rows = conn.execute("SELECT id, tenant_id, text FROM chunks").fetchall()
        empty_docs = conn.execute("SELECT id, tenant_id FROM documents").fetchall()
    assert empty_rows == []
    assert empty_docs == []
