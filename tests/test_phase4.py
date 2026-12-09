from fastapi.testclient import TestClient

from app.db import create_collection, get_stats, insert_request_log
from app.main import app


def test_stats_empty_db():
    stats = get_stats()
    assert stats["summary"]["total_requests"] == 0
    assert stats["summary"]["total_cost_usd"] == 0.0
    assert stats["summary"]["cache_hit_rate"] == 0.0
    assert stats["route_split"] == {"small": 0, "large": 0, "cache": 0}
    assert stats["slowest_requests"] == []


def test_stats_aggregations_percentiles_and_filters():
    create_collection("c1")
    create_collection("c2")

    insert_request_log(
        question="Q1",
        collection_id="c1",
        cache_hit=False,
        similarity=None,
        route="large",
        model="m-large",
        input_tokens=1000,
        output_tokens=200,
        cost_usd=0.002,
        latency_ms=1200,
        escalated=False,
        mode="baseline",
    )
    insert_request_log(
        question="Q2",
        collection_id="c2",
        cache_hit=False,
        similarity=None,
        route="large",
        model="m-large",
        input_tokens=1200,
        output_tokens=300,
        cost_usd=0.004,
        latency_ms=1800,
        escalated=False,
        mode="baseline",
    )
    insert_request_log(
        question="Q3",
        collection_id="c1",
        cache_hit=False,
        similarity=None,
        route="small",
        model="m-small",
        input_tokens=500,
        output_tokens=100,
        cost_usd=0.0005,
        latency_ms=400,
        escalated=True,
        mode="cache_route",
    )
    insert_request_log(
        question="Q3 reworded",
        collection_id="c1",
        cache_hit=True,
        similarity=0.95,
        route="cache",
        model="m-small",
        input_tokens=0,
        output_tokens=0,
        cost_usd=0.0,
        latency_ms=25,
        escalated=False,
        mode="cache_route",
    )

    all_stats = get_stats()
    assert all_stats["summary"]["total_requests"] == 4
    assert all_stats["summary"]["total_cost_usd"] == 0.0065
    assert all_stats["summary"]["cache_hit_rate"] == 25.0
    assert all_stats["summary"]["escalated_count"] == 1
    assert all_stats["route_split"] == {"small": 1, "large": 2, "cache": 1}
    assert all_stats["latency_percentiles"]["cache_hit"]["p50"] == 25.0
    assert all_stats["latency_percentiles"]["cache_miss"]["count"] == 3
    assert all_stats["slowest_requests"][0]["question"] == "Q2"
    assert all_stats["most_expensive_requests"][0]["question"] == "Q2"
    assert len(all_stats["cost_over_time"]) == 4
    assert all_stats["cost_over_time"][-1]["cumulative_cost_usd"] == 0.0065

    cr_stats = get_stats(mode="cache_route")
    assert cr_stats["summary"]["total_requests"] == 2
    assert cr_stats["summary"]["cache_hit_rate"] == 50.0

    c1_stats = get_stats(collection_id="c1")
    assert c1_stats["summary"]["total_requests"] == 3


def test_dashboard_and_stats_routes(auth_headers):
    with TestClient(app) as client:
        client.post("/collections", json={"id": "demo"}, headers=auth_headers)

        cols = client.get("/collections")
        assert cols.status_code == 200
        assert cols.json()[0]["id"] == "demo"

        stats = client.get("/stats")
        assert stats.status_code == 200
        assert stats.json()["summary"]["total_requests"] == 0

        dash = client.get("/dashboard")
        assert dash.status_code == 200
        assert "text/html" in dash.headers["content-type"]
        assert "Cost Over Time" in dash.text
        assert "Latency p50 / p95" in dash.text
        assert "Cache Hit Rate Over Time" in dash.text
        assert "Small vs. Large vs. Cache Split" in dash.text
