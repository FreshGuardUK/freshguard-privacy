"""Item-level and text-level differencing.

Only comparable fields (``ExtractedItem.comparable()``) are diffed. Lists are
compared as sets (so re-ordering is not a change), dicts per key (so a spec
table reports exactly which rows changed), strings after whitespace/Unicode
normalisation.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any

from wmi.adapters.base import ExtractedItem
from wmi.extract.normalise import clean_text
from wmi.extract.parsers import normalise_spec_text


@dataclass
class FieldChange:
    field: str
    old: Any
    new: Any
    added: list[Any] = field(default_factory=list)
    removed: list[Any] = field(default_factory=list)
    changed: dict[str, tuple[Any, Any]] = field(default_factory=dict)  # for dict fields


@dataclass
class ItemChange:
    kind: str  # added | removed | modified | returned
    key: str
    old: dict[str, Any] | None  # previous comparable snapshot
    new: ExtractedItem | None
    fields: list[FieldChange] = field(default_factory=list)


def _norm_scalar(v: Any) -> Any:
    if isinstance(v, str):
        return clean_text(v)
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def diff_fields(old: dict[str, Any], new: dict[str, Any]) -> list[FieldChange]:
    changes: list[FieldChange] = []
    for key in sorted(set(old) | set(new)):
        o, n = old.get(key), new.get(key)
        if isinstance(o, list) or isinstance(n, list):
            os_ = {clean_text(str(x)) for x in (o or [])}
            ns_ = {clean_text(str(x)) for x in (n or [])}
            if os_ != ns_:
                changes.append(FieldChange(key, o, n, added=sorted(ns_ - os_), removed=sorted(os_ - ns_)))
        elif isinstance(o, dict) or isinstance(n, dict):
            od, nd = o or {}, n or {}
            changed: dict[str, tuple[Any, Any]] = {}
            for sub in sorted(set(od) | set(nd)):
                ov, nv = od.get(sub), nd.get(sub)
                if ov is None or nv is None:
                    if ov != nv:
                        changed[sub] = (ov, nv)
                elif normalise_spec_text(str(ov)) != normalise_spec_text(str(nv)):
                    changed[sub] = (ov, nv)
            if changed:
                changes.append(FieldChange(key, o, n, changed=changed))
        elif _norm_scalar(o) != _norm_scalar(n):
            changes.append(FieldChange(key, o, n))
    return changes


def diff_items(
    previous: dict[str, dict[str, Any]],
    previous_status: dict[str, str],
    current: list[ExtractedItem],
) -> list[ItemChange]:
    """Compare stored items (key → comparable dict) against freshly extracted items.

    Reports ``added``, ``modified`` and ``returned`` (an item whose removal had
    been reported). Absences are counted by the scanner, which only reports a
    removal after several consecutive scans (see ``missing_scans_before_discontinued``).
    """
    changes: list[ItemChange] = []
    for item in current:
        old = previous.get(item.key)
        if old is None:
            changes.append(ItemChange("added", item.key, None, item))
            continue
        old_cmp = {k: v for k, v in old.items() if not k.startswith("_")}  # "_" keys are metadata
        fields = diff_fields(old_cmp, item.comparable())
        if previous_status.get(item.key) == "removed":
            changes.append(ItemChange("returned", item.key, old, item, fields))
        elif fields:
            changes.append(ItemChange("modified", item.key, old, item, fields))
    return changes


def text_diff(old: str, new: str, *, context: int = 1, max_lines: int = 60) -> tuple[str, int]:
    """Unified diff of normalised text and number of changed characters."""
    old_lines, new_lines = old.splitlines(), new.splitlines()
    diff = list(difflib.unified_diff(old_lines, new_lines, "previous", "current", n=context, lineterm=""))
    changed_chars = sum(len(l) - 1 for l in diff if (l.startswith("+") or l.startswith("-"))
                        and not l.startswith("+++") and not l.startswith("---"))
    if len(diff) > max_lines:
        diff = diff[:max_lines] + [f"… ({len(diff) - max_lines} more diff lines)"]
    return "\n".join(diff), changed_chars
