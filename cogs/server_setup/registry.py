from collections.abc import Callable
from typing import Any

VIEW_REGISTRY: dict[str, Any] = {}


def register_view(name: str) -> Callable[[type[Any]], type[Any]]:
    """Decorator to register a setup view in the decoupled navigation registry."""
    def decorator(cls: type[Any]) -> type[Any]:
        VIEW_REGISTRY[name] = cls
        return cls
    return decorator


def get_view(name: str) -> Any | None:
    """Retrieves a registered setup view by identifier."""
    return VIEW_REGISTRY.get(name)

