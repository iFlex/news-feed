"""Source adapters. Importing this package registers all built-in adapters.

To add a new source type: create a module with a SourceAdapter subclass, call
`register(MyAdapter())` at the bottom, and import the module here.
"""

from app.adapters import (  # noqa: F401  (registration side effects)
    arxiv,
    bluesky,
    clinical_trials,
    eu_initiatives,
    eurlex,
    github,
    news,
    openalex,
    openlibrary,
    pubmed,
    rss,
    youtube,
)
from app.adapters.registry import all_adapters, get_adapter

__all__ = ["all_adapters", "get_adapter"]
