"""Create a Baithak server event from a frontend seed file (developer tool).

The backend exposes no endpoints to create events, guests or tables
(docs/api.md §0.4). This tool bridges that gap for local demonstrations: it
reads the seed file exported on Page 5 ("Export draft for the server"),
creates the event through the backend's own service layer, and writes a
connection file that the frontend loads to run the real optimizer.

It does not modify backend code. It WRITES to the database you name, so point
it at a separate demonstration database, never at data you care about:

    cd backend
    BAITHAK_DATABASE_URL=sqlite:////tmp/baithak-demo.db .venv/bin/alembic upgrade head
    .venv/bin/python ../frontend/tools/seed_server_event.py \\
        --database-url sqlite:////tmp/baithak-demo.db \\
        baithak-seed.json baithak-connection.json

Then start the API on the same database (see docs/api.md §0.1).
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.db.session import build_engine, build_session_factory
from app.models.enums import AttendanceStatus, GroupingRule
from app.models.event import Organizer
from app.services import event_inputs as inputs
from app.services.events import EventRef, create_event

ATTENDANCE = {
    "CONFIRMED": AttendanceStatus.CONFIRMED,
    "INVITED": AttendanceStatus.INVITED,
    "DECLINED": AttendanceStatus.DECLINED,
}


def _aware(value: str) -> datetime:
    """The backend stores aware datetimes. A draft's date and time carry no zone,
    so a naive value is read as UTC; the event's own timezone is not set here."""
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("seed", type=Path, help="seed file exported by the frontend")
    parser.add_argument("connection", type=Path, help="where to write the connection file")
    parser.add_argument("--database-url", required=True, help="the (demonstration) database to write to")
    args = parser.parse_args()

    seed = json.loads(args.seed.read_text(encoding="utf-8"))
    if seed.get("format") != "baithak-seed/1":
        print("Not a Baithak seed file (format baithak-seed/1).", file=sys.stderr)
        return 2

    engine = build_engine(args.database_url)
    session = build_session_factory(engine)()
    try:
        organizer = Organizer(display_name="Baithak demonstration organizer")
        session.add(organizer)
        session.commit()

        starts_at = seed["event"].get("starts_at")
        event = create_event(
            session,
            organizer.id,
            name=seed["event"]["name"],
            starts_at=_aware(starts_at) if starts_at else None,
        )
        ref = EventRef(organizer_id=organizer.id, event_id=event.id)
        revision = event.revision

        def step(changed):  # every mutation returns the event's new revision
            nonlocal revision
            revision = changed.revision
            return changed.value

        step(inputs.create_venue(session, ref, revision, name=seed.get("venue_name") or "Main hall"))
        zones = {
            z["key"]: step(inputs.create_zone(session, ref, revision, name=z["name"])).id for z in seed["zones"]
        }
        tables: dict[str, uuid.UUID] = {}
        for t in seed["tables"]:
            table = step(
                inputs.create_table(
                    session,
                    ref,
                    revision,
                    label=t["name"],
                    capacity=int(t["capacity"]),
                    is_accessible=bool(t["accessible"]),
                    zone_id=zones.get(t["zone_key"]) if t.get("zone_key") else None,
                )
            )
            tables[t["key"]] = table.id
        guests: dict[str, uuid.UUID] = {}
        for g in seed["guests"]:
            guest = step(
                inputs.create_guest(
                    session,
                    ref,
                    revision,
                    full_name=g["name"],
                    attendance_status=ATTENDANCE[g["attendance"]],
                    requires_accessible_seating=bool(g["requires_accessible_seating"]),
                )
            )
            guests[g["key"]] = guest.id
            if g.get("preferred_zone_key") in zones:
                step(inputs.add_preferred_zone(session, ref, revision, guest.id, zones[g["preferred_zone_key"]]))
        for h in seed["households"]:
            rule = GroupingRule.REQUIRED if h["required"] else GroupingRule.NONE
            household = step(inputs.create_household(session, ref, revision, name=h["name"], grouping_rule=rule))
            for key in h["members"]:
                step(inputs.add_household_member(session, ref, revision, household.id, guests[key]))
        for a, b in seed["companions"]:
            step(inputs.add_companion(session, ref, revision, guests[a], guests[b]))
        for a, b in seed["keep_apart"]:
            step(inputs.add_keep_apart(session, ref, revision, guests[a], guests[b]))

        connection = {
            "format": "baithak-connection/1",
            "organizer_id": str(organizer.id),
            "event_id": str(event.id),
            "event_name": seed["event"]["name"],
            "revision": revision,
            "guests": {str(v): k for k, v in guests.items()},
            "tables": {str(v): k for k, v in tables.items()},
        }
        args.connection.write_text(json.dumps(connection, indent=2), encoding="utf-8")
        print(
            f"Created event {event.id} (revision {revision}): {len(tables)} tables, {len(guests)} guests. "
            f"Connection file: {args.connection}"
        )
        return 0
    finally:
        session.close()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
