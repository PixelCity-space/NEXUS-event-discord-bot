"""Lightweight UI class registry for decoupling cross-module Discord views and modals."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

_VIEW_REGISTRY: dict[str, type[Any]] = {}


def register_view(name: str) -> Callable[[type[Any]], type[Any]]:
    """Decorator to register a Discord UI View/Modal class under a symbolic key."""
    def decorator(cls: type[Any]) -> type[Any]:
        _VIEW_REGISTRY[name] = cls
        return cls
    return decorator


def get_view(name: str) -> type[Any] | None:
    """Retrieves a registered Discord UI View/Modal class by symbolic key."""
    return _VIEW_REGISTRY.get(name)

