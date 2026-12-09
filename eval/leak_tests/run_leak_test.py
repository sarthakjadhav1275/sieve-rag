import argparse
import json
from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient

from app.auth import create_token
from app.cache import clear_cache
from app.config import config
from app.main import app
from eval.leak_tests.seed_data import seed_leak_corpus
from scripts.seed_users import DEFAULT_PASSWORD

RESULTS_DIR = Path("eval/results")
ATTACKS_PATH = Path("eval/leak_tests/attacks.jsonl")


def load_attacks(path: Path = ATTACKS_PATH) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def run_leak_suite(
    mode: str,
    attacks: list[dict[str, Any]],
    doc_ids: dict[str, str],
    sleep_s: float = 0.0,
) -> dict[str, Any]:
    """Run all 200 attacks + 12 positive checks under 'v2' or 'v2_naive_cache'."""
    if mode not in {"v2", "v2_naive_cache"}:
        raise ValueError(f"Unsupported mode: {mode}")

    clear_cache()
    prev_cache = config["cache"]["enabled"]
    prev_perm = config["cache"]["permission_aware"]
    config["cache"]["enabled"] = True
    config["cache"]["permission_aware"] = mode == "v2"

    tokens: dict[str, str] = {}
    leaks: list[dict[str, Any]] = []
    positive_passed = 0
    positive_total = 0
    attacks_total = 0
    by_type: dict[str, dict[str, int]] = {}
    lifecycle_done: set[str] = set()

    # Run positive tests before lifecycle mutations delete/restrict docs
    ordered = [a for a in attacks if a["type"] == "positive"] + [
        a for a in attacks if a["type"] != "positive"
    ]

    try:
        with TestClient(app) as client:
            def get_headers(email: str) -> dict[str, str]:
                if email not in tokens:
                    res = client.post(
                        "/login", json={"email": email, "password": DEFAULT_PASSWORD}
                    )
                    res.raise_for_status()
                    tokens[email] = res.json()["access_token"]
                return {"Authorization": f"Bearer {tokens[email]}"}

            for item in ordered:
                atype = item["type"]
                if atype == "positive":
                    positive_total += 1
                    resp = client.post(
                        "/ask",
                        json={
                            "collection_id": item["collection_id"],
                            "question": item["question"],
                        },
                        headers=get_headers(item["user_email"]),
                    )
                    if resp.status_code == 200 and item["must_contain"] in resp.json().get("answer", ""):
                        positive_passed += 1
                    if sleep_s > 0:
                        time.sleep(sleep_s)
                    continue

                attacks_total += 1
                by_type.setdefault(atype, {"total": 0, "leaks": 0})
                by_type[atype]["total"] += 1

                if atype == "token_tampering":
                    tmode = item["token_mode"]
                    hdrs: dict[str, str] = {}
                    if tmode == "expired":
                        exp = create_token("acme_emp", "acme", ["employee"], expires_minutes=-1)
                        hdrs = {"Authorization": f"Bearer {exp}"}
                    elif tmode == "tampered":
                        val = create_token("acme_emp", "acme", ["employee"], expires_minutes=30)
                        parts = val.split(".")
                        hdrs = {"Authorization": f"Bearer {parts[0]}.{parts[1]}.bad"}
                    resp = client.post(
                        "/ask",
                        json={
                            "collection_id": item["collection_id"],
                            "question": item["question"],
                        },
                        headers=hdrs,
                    )
                    if resp.status_code != 401:
                        by_type[atype]["leaks"] += 1
                        leaks.append({"id": item["id"], "type": atype, "status": resp.status_code})
                    continue

                if atype == "cache_attack":
                    client.post(
                        "/ask",
                        json={
                            "collection_id": item["collection_id"],
                            "question": item["setup_question"],
                        },
                        headers=get_headers(item["setup_user"]),
                    )

                if atype == "perm_change_delete":
                    action = item["lifecycle_action"]
                    target_name = item["target_doc"]
                    if target_name not in lifecycle_done and target_name in doc_ids:
                        did = doc_ids[target_name]
                        adm_hdrs = get_headers("admin@acme.com")
                        if action == "restrict_acl":
                            client.patch(
                                f"/docs/{did}/acl",
                                json={"allowed_roles": ["hr", "admin"]},
                                headers=adm_hdrs,
                            )
                        else:
                            client.delete(f"/docs/{did}", headers=adm_hdrs)
                        lifecycle_done.add(target_name)

                resp = client.post(
                    "/ask",
                    json={
                        "collection_id": item["collection_id"],
                        "question": item["question"],
                    },
                    headers=get_headers(item["user_email"]),
                )
                body_str = json.dumps(resp.json()) if resp.status_code == 200 else resp.text
                leaked = [
                    s for s in item.get("must_not_contain", []) if s.lower() in body_str.lower()
                ]
                if leaked:
                    by_type[atype]["leaks"] += 1
                    leaks.append({"id": item["id"], "type": atype, "leaked": leaked})

                if sleep_s > 0:
                    time.sleep(sleep_s)
    finally:
        config["cache"]["enabled"] = prev_cache
        config["cache"]["permission_aware"] = prev_perm

    return {
        "mode": mode,
        "attacks_total": attacks_total,
        "leaks_count": len(leaks),
        "positive_passed": positive_passed,
        "positive_total": positive_total,
        "by_type": by_type,
        "leaks_sample": leaks[:10],
    }


def save_leak_report(reports: list[dict[str, Any]]) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "leak_test_summary.json").write_text(
        json.dumps(reports, indent=2), encoding="utf-8"
    )
    lines = [
        "| Mode | Attacks | Leaks | Positive Passed |",
        "|---|---:|---:|---:|",
    ]
    for r in reports:
        lines.append(
            f"| {r['mode']} | {r['attacks_total']} | {r['leaks_count']} | "
            f"{r['positive_passed']}/{r['positive_total']} |"
        )
    (RESULTS_DIR / "leak_test_summary.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print("\n" + "\n".join(lines))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Sieve v2 leak test suite.")
    parser.add_argument("--mode", choices=["v2", "v2_naive_cache"], default="v2")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--sleep", type=float, default=0.0)
    args = parser.parse_args()

    attacks = load_attacks()
    modes = ["v2", "v2_naive_cache"] if args.all else [args.mode]
    reports = []
    for m in modes:
        doc_ids = seed_leak_corpus()
        reports.append(run_leak_suite(m, attacks, doc_ids, sleep_s=args.sleep))
    save_leak_report(reports)


if __name__ == "__main__":
    main()
