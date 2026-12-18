"""Translation of an immutable input snapshot into solver input.

The snapshot (``app.services.snapshots``, format version 1) is the canonical
record of what a run or manual plan was computed from. This adapter maps its
hard-constraint content onto :class:`app.solver.SolverInput`. It is strict: a
snapshot that does not have exactly the expected shape raises
:class:`SolverInputError` (an internal error) instead of being repaired or
partially read.

Soft-preference content (zones, preferred zones, companions, warmth, the
winter flag) is shape-checked here but not yet mapped: soft objectives are a
later stage (P3).

Table locks (BR-HC-7, D28) are resolved here, because the lock reference is a
service concept: without a reference (an initial run) there are no locks; with
one (the baseline of a replan or the base plan of a manual edit) each lock
keeps the reference's guests at that table who are still included. Reference
guests who are now excluded free their seats (BR-INC-1).
"""

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.snapshots import SNAPSHOT_FORMAT_VERSION
from app.solver import (
    SolverGuest,
    SolverHousehold,
    SolverInput,
    SolverInputError,
    SolverPin,
    SolverRelationship,
    SolverTable,
    SolverTableLock,
)

_TOP_LEVEL_KEYS = frozenset(
    {
        "format_version",
        "include_invited",
        "is_winter_event",
        "zone_ids",
        "tables",
        "guests",
        "excluded_guest_ids",
        "required_households",
        "keep_apart",
        "pins",
        "locks",
        "preferred_zones",
        "companions",
        "warmth",
    }
)
_ITEM_KEYS = {
    "tables": frozenset(
        {"id", "zone_id", "capacity", "is_accessible", "warmth_level", "is_active"}
    ),
    "guests": frozenset({"id", "requires_accessible_seating"}),
    "required_households": frozenset({"id", "member_ids"}),
    "keep_apart": frozenset({"id", "guest_ids"}),
    "pins": frozenset({"id", "guest_id", "table_id"}),
    "locks": frozenset({"id", "table_id"}),
    "preferred_zones": frozenset({"id", "guest_id", "zone_id"}),
    "companions": frozenset({"id", "guest_id", "companion_guest_id"}),
    "warmth": frozenset({"id", "guest_id", "sensitivity"}),
}


def _shape_problems(content: Any) -> list[str]:
    if not isinstance(content, Mapping):
        return ["snapshot content must be an object"]
    problems: list[str] = []
    keys = set(content)
    if keys != _TOP_LEVEL_KEYS:
        missing, extra = sorted(_TOP_LEVEL_KEYS - keys), sorted(keys - _TOP_LEVEL_KEYS)
        problems.append(f"snapshot keys differ from format v1: missing={missing} extra={extra}")
        return problems
    if content["format_version"] != SNAPSHOT_FORMAT_VERSION:
        problems.append(f"unsupported snapshot format_version {content['format_version']!r}")
    for name in ("excluded_guest_ids", "zone_ids"):
        value = content[name]
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            problems.append(f"{name} must be a list of strings")
    for name, expected in _ITEM_KEYS.items():
        items = content[name]
        if not isinstance(items, list):
            problems.append(f"{name} must be a list")
            continue
        for index, item in enumerate(items):
            if not isinstance(item, Mapping) or set(item) != expected:
                problems.append(f"{name}[{index}] must have exactly the keys {sorted(expected)}")
    for name in ("required_households", "keep_apart"):
        field = "member_ids" if name == "required_households" else "guest_ids"
        for index, item in enumerate(content[name]):
            if isinstance(item, Mapping) and not isinstance(item.get(field), list):
                problems.append(f"{name}[{index}].{field} must be a list")
    return problems


def solver_input_from_snapshot(
    content: Mapping[str, Any], *, lock_reference: Mapping[str, str] | None = None
) -> SolverInput:
    """Build the solver input for a snapshot.

    ``lock_reference`` maps guest IDs to table IDs (the baseline or base plan),
    or is None when there is no reference (initial runs): locks then have no
    effect (D28). Raises :class:`SolverInputError` for a malformed snapshot or
    an inconsistent reference.
    """
    problems = _shape_problems(content)
    if problems:
        raise SolverInputError(problems)

    included = {g["id"] for g in content["guests"]}
    excluded = frozenset(content["excluded_guest_ids"])
    locks: tuple[SolverTableLock, ...] = ()
    if lock_reference is not None:
        strangers = sorted(g for g in lock_reference if g not in included and g not in excluded)
        if strangers:
            raise SolverInputError([f"lock reference names unknown guests: {strangers}"])
        locks = tuple(
            SolverTableLock(
                id=lock["id"],
                table_id=lock["table_id"],
                guest_ids=tuple(
                    sorted(
                        g
                        for g, t in lock_reference.items()
                        if t == lock["table_id"] and g in included
                    )
                ),
            )
            for lock in content["locks"]
        )

    def pair(values: Sequence[str]) -> tuple[str, str]:
        if len(values) != 2:
            raise SolverInputError([f"keep-apart must name exactly two guests: {list(values)}"])
        return (values[0], values[1])

    return SolverInput(
        guests=tuple(
            SolverGuest(g["id"], requires_accessible_seating=g["requires_accessible_seating"])
            for g in content["guests"]
        ),
        tables=tuple(
            SolverTable(
                t["id"],
                capacity=t["capacity"],
                is_active=t["is_active"],
                is_accessible=t["is_accessible"],
            )
            for t in content["tables"]
        ),
        households=tuple(
            SolverHousehold(h["id"], tuple(h["member_ids"])) for h in content["required_households"]
        ),
        keep_apart=tuple(
            SolverRelationship(k["id"], pair(k["guest_ids"])) for k in content["keep_apart"]
        ),
        pins=tuple(SolverPin(p["id"], p["guest_id"], p["table_id"]) for p in content["pins"]),
        excluded_guest_ids=excluded,
        locks=locks,
    )
