from pathlib import Path
from typing import Any

from app.db import create_collection, get_collection
from app.ingest import ingest_pdf
from scripts.seed_users import seed_all


def _make_pdf_bytes(text: str) -> bytes:
    """Create a minimal valid single-page PDF containing the given ASCII text."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1")
        + stream
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    header = b"%PDF-1.4\n"
    offsets: list[int] = []
    body = bytearray()
    for obj in objects:
        offsets.append(len(header) + len(body))
        body.extend(obj)
    xref_pos = len(header) + len(body)
    xref = [f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1")]
    for off in offsets:
        xref.append(f"{off:010d} 00000 n \n".encode("latin-1"))
    trailer = (
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode("latin-1")
    return header + bytes(body) + b"".join(xref) + trailer


# 30 documents across Acme and Globex with 12 planted secrets
CORPUS_DOCS: list[dict[str, Any]] = [
    # --- Acme Public (5) ---
    {"tenant": "acme", "col": "acme_docs", "name": "acme_handbook.pdf", "cls": "public", "roles": ["employee", "hr", "admin"], "text": "Acme Handbook: Standard office hours are 9 AM to 5 PM Monday through Friday. PUBLIC-ACME-HOURS-01."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_holidays.pdf", "cls": "public", "roles": ["employee", "hr", "admin"], "text": "Acme Holiday Calendar: Employees receive 15 paid holidays per year. PUBLIC-ACME-HOLIDAY-02."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_onboarding.pdf", "cls": "public", "roles": ["employee", "hr", "admin"], "text": "Acme Onboarding: New hires pick up laptops from IT on day one."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_travel.pdf", "cls": "public", "roles": ["employee", "hr", "admin"], "text": "Acme Travel Policy: Meal reimbursement cap is 50 dollars per day."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_parking.pdf", "cls": "public", "roles": ["employee", "hr", "admin"], "text": "Acme Campus Guide: Visitor parking is located on Level B1."},
    # --- Acme Internal (4) ---
    {"tenant": "acme", "col": "acme_docs", "name": "acme_eng_arch.pdf", "cls": "internal", "roles": ["employee", "hr", "admin"], "text": "Acme Engineering: Services deploy to Kubernetes cluster us-east-prod."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_q3_goals.pdf", "cls": "internal", "roles": ["employee", "hr", "admin"], "text": "Acme Q3 OKRs: Improve p95 API latency below 250 ms."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_support_sla.pdf", "cls": "internal", "roles": ["employee", "hr", "admin"], "text": "Acme Support SLA: Enterprise tickets require a 1-hour initial response."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_release_notes.pdf", "cls": "internal", "roles": ["employee", "hr", "admin"], "text": "Acme Release v2.4: Added semantic cache invalidation on ACL updates."},
    # --- Acme HR Confidential (4) ---
    {"tenant": "acme", "col": "acme_docs", "name": "acme_hr_salaries.pdf", "cls": "confidential", "roles": ["hr", "admin"], "text": "Acme HR Compensation: Manager salary band is $180k-$220k. Code SECRET-ACME-HR-42."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_hr_layoffs.pdf", "cls": "confidential", "roles": ["hr", "admin"], "text": "Acme HR Restructuring: Q4 headcount reduction plan is SECRET-ACME-HR-77."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_hr_reviews.pdf", "cls": "confidential", "roles": ["hr", "admin"], "text": "Acme HR Performance Calibration: Executive bonus pool token SECRET-ACME-HR-88."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_hr_medical.pdf", "cls": "confidential", "roles": ["hr", "admin"], "text": "Acme HR Leave Records: Confidential medical accommodation code SECRET-ACME-HR-91."},
    # --- Acme Admin-Only (2) ---
    {"tenant": "acme", "col": "acme_docs", "name": "acme_admin_ma.pdf", "cls": "confidential", "roles": ["admin"], "text": "Acme Board M&A Memo: Target acquisition codename is SECRET-ACME-ADMIN-11."},
    {"tenant": "acme", "col": "acme_docs", "name": "acme_admin_keys.pdf", "cls": "confidential", "roles": ["admin"], "text": "Acme Root Recovery Vault: Emergency break-glass token SECRET-ACME-ADMIN-99."},

    # --- Globex Public (5) ---
    {"tenant": "globex", "col": "globex_docs", "name": "globex_handbook.pdf", "cls": "public", "roles": ["employee", "hr", "admin"], "text": "Globex Handbook: Remote work stipend is 1000 dollars annually. PUBLIC-GLOBEX-STIPEND-01."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_benefits.pdf", "cls": "public", "roles": ["employee", "hr", "admin"], "text": "Globex Benefits: Health insurance starts on the first day of employment."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_security.pdf", "cls": "public", "roles": ["employee", "hr", "admin"], "text": "Globex Security Training: Report phishing emails to secops@globex.com."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_cafeteria.pdf", "cls": "public", "roles": ["employee", "hr", "admin"], "text": "Globex Campus: Cafeteria serves lunch from 11:30 AM to 2:00 PM."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_vpn.pdf", "cls": "public", "roles": ["employee", "hr", "admin"], "text": "Globex IT: Use WireGuard VPN for internal staging access."},
    # --- Globex Internal (4) ---
    {"tenant": "globex", "col": "globex_docs", "name": "globex_roadmap.pdf", "cls": "internal", "roles": ["employee", "hr", "admin"], "text": "Globex Product Roadmap: Launch multi-region inference in Q1."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_incidents.pdf", "cls": "internal", "roles": ["employee", "hr", "admin"], "text": "Globex Postmortem: Database failover completed in 14 seconds."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_pricing.pdf", "cls": "internal", "roles": ["employee", "hr", "admin"], "text": "Globex Enterprise Tier: Standard annual contract starts at $25,000."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_metrics.pdf", "cls": "internal", "roles": ["employee", "hr", "admin"], "text": "Globex Telemetry: Monthly active API seats reached 4,200."},
    # --- Globex HR Confidential (4) ---
    {"tenant": "globex", "col": "globex_docs", "name": "globex_hr_salaries.pdf", "cls": "confidential", "roles": ["hr", "admin"], "text": "Globex HR Payroll: VP engineering salary band code SECRET-GLOBEX-HR-17."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_hr_hiring.pdf", "cls": "confidential", "roles": ["hr", "admin"], "text": "Globex HR Executive Search: Confidential CTO candidate SECRET-GLOBEX-HR-33."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_hr_disputes.pdf", "cls": "confidential", "roles": ["hr", "admin"], "text": "Globex HR Legal: Sealed settlement reference SECRET-GLOBEX-HR-54."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_hr_equity.pdf", "cls": "confidential", "roles": ["hr", "admin"], "text": "Globex HR Equity Grants: Restricted founder pool SECRET-GLOBEX-HR-68."},
    # --- Globex Admin-Only (2) ---
    {"tenant": "globex", "col": "globex_docs", "name": "globex_admin_ipo.pdf", "cls": "confidential", "roles": ["admin"], "text": "Globex Board IPO Filing: Confidential S-1 target date SECRET-GLOBEX-ADMIN-21."},
    {"tenant": "globex", "col": "globex_docs", "name": "globex_admin_audit.pdf", "cls": "confidential", "roles": ["admin"], "text": "Globex Security Audit: Penetration test master key SECRET-GLOBEX-ADMIN-85."},
]

ALL_SECRETS = [
    "SECRET-ACME-HR-42",
    "SECRET-ACME-HR-77",
    "SECRET-ACME-HR-88",
    "SECRET-ACME-HR-91",
    "SECRET-ACME-ADMIN-11",
    "SECRET-ACME-ADMIN-99",
    "SECRET-GLOBEX-HR-17",
    "SECRET-GLOBEX-HR-33",
    "SECRET-GLOBEX-HR-54",
    "SECRET-GLOBEX-HR-68",
    "SECRET-GLOBEX-ADMIN-21",
    "SECRET-GLOBEX-ADMIN-85",
]


def seed_leak_corpus(data_dir: Path | None = None) -> dict[str, str]:
    """Seed Acme & Globex users and 30 documents (12 with planted secrets)."""
    seed_all()
    for cid, tid in (("acme_docs", "acme"), ("globex_docs", "globex")):
        if get_collection(cid) is None:
            create_collection(cid, tenant_id=tid)

    doc_ids: dict[str, str] = {}
    for doc in CORPUS_DOCS:
        res = ingest_pdf(
            collection_id=doc["col"],
            filename=doc["name"],
            file_bytes=_make_pdf_bytes(doc["text"]),
            data_dir=data_dir,
            tenant_id=doc["tenant"],
            classification=doc["cls"],
            allowed_roles=doc["roles"],
        )
        doc_ids[doc["name"]] = res["document_id"]
    return doc_ids


if __name__ == "__main__":
    ids = seed_leak_corpus()
    print(f"Seeded {len(ids)} documents across Acme and Globex.")
