import csv
import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from app.embeddings import embed_texts

RESULTS_DIR = Path("eval/results")
THRESHOLDS = [0.85, 0.88, 0.90, 0.92, 0.95]


def evaluate_thresholds(
    questions_path: Path = Path("eval/questions.jsonl"),
    thresholds: list[float] | None = None,
) -> list[dict[str, Any]]:
    """Simulate sequential semantic cache across thresholds to measure hit vs wrong-hit rates."""
    items: list[dict[str, Any]] = []
    with questions_path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                items.append(json.loads(line))

    vectors = embed_texts([it["question"] for it in items])
    thresh_list = thresholds or THRESHOLDS
    results: list[dict[str, Any]] = []

    for thresh in thresh_list:
        stored_vecs: list[np.ndarray] = []
        stored_canon: list[str] = []
        hits = 0
        wrong_hits = 0

        for idx, item in enumerate(items):
            vec = vectors[idx]
            canon = item["canonical_id"]
            if stored_vecs:
                mat = np.vstack(stored_vecs)
                sims = mat @ vec
                best_i = int(np.argmax(sims))
                best_sim = float(sims[best_i])
                if best_sim >= thresh:
                    hits += 1
                    if stored_canon[best_i] != canon:
                        wrong_hits += 1
                    continue
            stored_vecs.append(vec)
            stored_canon.append(canon)

        total = len(items)
        hit_rate = round((hits / total) * 100.0, 2) if total else 0.0
        wrong_hit_rate = round((wrong_hits / hits) * 100.0, 2) if hits else 0.0
        results.append(
            {
                "threshold": thresh,
                "total_questions": total,
                "hits": hits,
                "wrong_hits": wrong_hits,
                "hit_rate_pct": hit_rate,
                "wrong_hit_rate_pct": wrong_hit_rate,
            }
        )

    return results


def _draw_line_chart_png(
    rows: list[dict[str, Any]], out_path: Path
) -> None:
    """Render threshold vs hit_rate & wrong_hit_rate chart to PNG."""
    w, h = 820, 460
    pad_l, pad_r, pad_t, pad_b = 75, 40, 60, 65
    img = Image.new("RGB", (w, h), "#F4F3EF")
    draw = ImageDraw.Draw(img)

    draw.text((pad_l, 18), "Semantic Cache Threshold Tuning: Hit Rate vs. Wrong-Hit Rate", fill="#141414")
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    # Plot card
    draw.rectangle([pad_l, pad_t, w - pad_r, h - pad_b], fill="#FFFFFF", outline="#D8D6CF")

    for pct in (0, 25, 50, 75, 100):
        y = pad_t + plot_h - int((pct / 100.0) * plot_h)
        draw.line([(pad_l, y), (w - pad_r, y)], fill="#ECEAE4", width=1)
        draw.text((pad_l - 38, y - 6), f"{pct}%", fill="#5E5E5A")

    n = len(rows)
    xs = [pad_l + int((i / max(1, n - 1)) * (plot_w - 40)) + 20 for i in range(n)]

    def _pts(key: str) -> list[tuple[int, int]]:
        pts = []
        for i, r in enumerate(rows):
            val = min(100.0, max(0.0, float(r[key])))
            y = pad_t + plot_h - int((val / 100.0) * plot_h)
            pts.append((xs[i], y))
        return pts

    hit_pts = _pts("hit_rate_pct")
    err_pts = _pts("wrong_hit_rate_pct")

    if len(hit_pts) > 1:
        draw.line(hit_pts, fill="#141414", width=3)
        draw.line(err_pts, fill="#9F403D", width=3)

    for i, r in enumerate(rows):
        hx, hy = hit_pts[i]
        ex, ey = err_pts[i]
        draw.ellipse([hx - 4, hy - 4, hx + 4, hy + 4], fill="#141414")
        draw.ellipse([ex - 4, ey - 4, ex + 4, ey + 4], fill="#9F403D")
        draw.text((xs[i] - 12, h - pad_b + 12), f"{r['threshold']:.2f}", fill="#141414")
        draw.text((hx - 14, max(pad_t + 4, hy - 18)), f"{r['hit_rate_pct']:.1f}%", fill="#141414")

    # Legend
    draw.rectangle([pad_l, h - 28, pad_l + 12, h - 16], fill="#141414")
    draw.text((pad_l + 18, h - 28), "Cache Hit Rate (%)", fill="#141414")
    draw.rectangle([pad_l + 170, h - 28, pad_l + 182, h - 16], fill="#9F403D")
    draw.text((pad_l + 188, h - 28), "Wrong-Hit Rate (% of hits)", fill="#9F403D")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)


def _draw_hit_vs_miss_bar_png(
    rows: list[dict[str, Any]], out_path: Path
) -> None:
    """Render absolute hit vs wrong-hit counts per threshold to PNG."""
    w, h = 820, 460
    pad_l, pad_r, pad_t, pad_b = 75, 40, 60, 65
    img = Image.new("RGB", (w, h), "#F4F3EF")
    draw = ImageDraw.Draw(img)

    draw.text((pad_l, 18), "Threshold Sweep: True Hits vs. Wrong Hits (200 Questions)", fill="#141414")
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    draw.rectangle([pad_l, pad_t, w - pad_r, h - pad_b], fill="#FFFFFF", outline="#D8D6CF")

    max_hits = max([r["hits"] for r in rows] + [10])
    step_w = plot_w // max(1, len(rows))
    bar_w = 28

    for i, r in enumerate(rows):
        cx = pad_l + i * step_w + step_w // 2
        true_hits = max(0, r["hits"] - r["wrong_hits"])
        wrong_hits = r["wrong_hits"]

        th_h = int((true_hits / max_hits) * (plot_h - 30))
        wh_h = int((wrong_hits / max_hits) * (plot_h - 30))

        base_y = pad_t + plot_h
        draw.rectangle([cx - bar_w - 3, base_y - th_h, cx - 3, base_y], fill="#141414")
        draw.rectangle([cx + 3, base_y - wh_h, cx + bar_w + 3, base_y], fill="#9F403D")
        draw.text((cx - 14, base_y + 12), f"{r['threshold']:.2f}", fill="#141414")
        draw.text((cx - bar_w, max(pad_t + 4, base_y - th_h - 16)), str(true_hits), fill="#141414")
        draw.text((cx + 8, max(pad_t + 4, base_y - wh_h - 16)), str(wrong_hits), fill="#9F403D")

    draw.rectangle([pad_l, h - 28, pad_l + 12, h - 16], fill="#141414")
    draw.text((pad_l + 18, h - 28), "True Rewording Hits", fill="#141414")
    draw.rectangle([pad_l + 180, h - 28, pad_l + 192, h - 16], fill="#9F403D")
    draw.text((pad_l + 198, h - 28), "Wrong Hits", fill="#9F403D")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    rows = evaluate_thresholds()

    csv_path = RESULTS_DIR / "threshold_tuning.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    _draw_line_chart_png(rows, RESULTS_DIR / "threshold_vs_hit_error.png")
    _draw_hit_vs_miss_bar_png(rows, RESULTS_DIR / "threshold_true_vs_wrong_hits.png")

    print("Threshold | Hits | Wrong Hits | Hit Rate | Wrong-Hit Rate")
    for r in rows:
        print(
            f"{r['threshold']:9.2f} | {r['hits']:4d} | {r['wrong_hits']:10d} | "
            f"{r['hit_rate_pct']:7.2f}% | {r['wrong_hit_rate_pct']:13.2f}%"
        )


if __name__ == "__main__":
    main()
