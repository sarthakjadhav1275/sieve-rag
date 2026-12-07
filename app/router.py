import re
from typing import Any

COMPLEX_KEYWORDS = (
    "compare",
    "difference",
    "why",
    "explain how",
    "pros and cons",
    "step by step",
)

_COMPLEX_PATTERNS = [
    re.compile(rf"\b{re.escape(kw)}\b", re.IGNORECASE) for kw in COMPLEX_KEYWORDS
]


def choose_route(
    question: str,
    chunks: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Choose 'small' or 'large' model using v1 heuristic rules."""
    words = question.split()
    if len(words) > 30:
        return "large", "long_question"

    if question.count("?") > 1:
        return "large", "multiple_questions"

    for pattern in _COMPLEX_PATTERNS:
        if pattern.search(question):
            return "large", "complex_keyword"

    if chunks:
        total_chunk_words = sum(len(str(c.get("text", "")).split()) for c in chunks)
        if len(chunks) >= 4 and total_chunk_words > 1200:
            return "large", "large_context"

    return "small", "simple_query"


def should_escalate(answer: str) -> bool:
    """Return True if a small-model answer is empty or expresses uncertainty."""
    cleaned = answer.strip().lower()
    if not cleaned:
        return True
    unsure_markers = (
        "i don't know",
        "i do not know",
        "not in the context",
    )
    return any(marker in cleaned for marker in unsure_markers)
