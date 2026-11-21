"""Adapter registry. Add a new adapter by importing its class here."""

from __future__ import annotations

from wmi.adapters.base import Adapter
from wmi.adapters.generic import GenericRssAdapter, GenericSitemapAdapter, HtmlSectionsAdapter, PageTextAdapter
from wmi.adapters.honda import HondaUkRangeAdapter, HondaUkSpecPageAdapter
from wmi.adapters.triumph import TriumphModelPageAdapter
from wmi.adapters.yamaha import YamahaProductAdapter

_CLASSES: list[type[Adapter]] = [
    PageTextAdapter,
    GenericRssAdapter,
    GenericSitemapAdapter,
    HtmlSectionsAdapter,
    HondaUkRangeAdapter,
    HondaUkSpecPageAdapter,
    YamahaProductAdapter,
    TriumphModelPageAdapter,
]

ADAPTERS: dict[str, type[Adapter]] = {cls.key: cls for cls in _CLASSES}


def get_adapter(key: str) -> Adapter:
    try:
        return ADAPTERS[key]()
    except KeyError as exc:
        raise KeyError(f"Unknown adapter '{key}'. Available: {', '.join(sorted(ADAPTERS))}") from exc


def list_adapters() -> list[dict]:
    return [
        {
            "key": cls.key,
            "label": cls.label,
            "description": cls.description,
            "default_source_type": cls.default_source_type,
            "expects_items": cls.expects_items,
            "version_on": cls.version_on,
            "config_help": cls.config_help,
        }
        for cls in _CLASSES
    ]
