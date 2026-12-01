"""On-demand AI summaries (reserved).

The API calls `get_summarizer().summarize(item)` only when the user presses "Summarize",
and caches the result in the `summaries` table. To enable summaries later, implement a
Summarizer (fetch the article text from item.url, call an LLM) and return it from
get_summarizer() based on settings.
"""

from __future__ import annotations

from typing import Protocol

from app.models import Item


class SummaryUnavailable(Exception):
    pass


class Summarizer(Protocol):
    model_name: str

    def summarize(self, item: Item) -> str: ...


class NullSummarizer:
    model_name = "none"

    def summarize(self, item: Item) -> str:
        raise SummaryUnavailable("AI summaries aren't configured yet — coming in a later phase.")


def get_summarizer() -> Summarizer:
    return NullSummarizer()
