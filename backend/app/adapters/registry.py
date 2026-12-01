from app.adapters.base import SourceAdapter

_REGISTRY: dict[str, SourceAdapter] = {}


def register(adapter: SourceAdapter) -> SourceAdapter:
    _REGISTRY[adapter.type_id] = adapter
    return adapter


def get_adapter(type_id: str) -> SourceAdapter:
    """Raises KeyError for unknown types."""
    return _REGISTRY[type_id]


def all_adapters() -> list[SourceAdapter]:
    # RSS first (the most common choice), then alphabetical.
    return sorted(_REGISTRY.values(), key=lambda a: (a.type_id != "rss", a.display_name.lower()))
