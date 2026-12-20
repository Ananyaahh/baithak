"""Plan retrieval and publication endpoints (P3.4).

Thin: organizer-scoped reads and ``publish_plan`` live in
:mod:`app.services.plans`; these handlers only translate HTTP to service calls
and serialize the result. Publishing is the only write here and is always an
explicit request (D6).
"""

import uuid
from http import HTTPStatus

from fastapi import APIRouter

from app.api.deps import DbSession, OrganizerId
from app.api.errors import ErrorResponse
from app.api.schemas.plans import PlanOut, PublicationCreate, PublicationMetaOut, PublicationOut
from app.core.exceptions import NotFoundError
from app.services.events import EventRef
from app.services.plans import (
    get_current_publication,
    get_plan,
    plan_details,
    publish_plan,
)

NO_PUBLISHED_PLAN = "no_published_plan"


def _error(description: str) -> dict[str, object]:
    return {"model": ErrorResponse, "description": description}


_UNAUTHORIZED = _error("No (valid) X-Baithak-Organizer-Id header.")


def build_plans_router() -> APIRouter:
    router = APIRouter(tags=["plans"])

    @router.get(
        "/events/{event_id}/plans/{plan_id}",
        response_model=PlanOut,
        responses={
            HTTPStatus.UNAUTHORIZED: _UNAUTHORIZED,
            HTTPStatus.NOT_FOUND: _error("No such event for this organizer, or no such plan."),
        },
    )
    def read_plan(
        event_id: uuid.UUID, plan_id: uuid.UUID, organizer_id: OrganizerId, session: DbSession
    ) -> PlanOut:
        """A stored plan with assignments, explanations, metrics and its current staleness."""
        plan = get_plan(session, EventRef(organizer_id, event_id), plan_id)
        return PlanOut.from_details(plan_details(session, plan))

    @router.get(
        "/events/{event_id}/publication",
        response_model=PublicationOut,
        responses={
            HTTPStatus.UNAUTHORIZED: _UNAUTHORIZED,
            HTTPStatus.NOT_FOUND: _error(
                "No such event for this organizer, or nothing published (no_published_plan)."
            ),
        },
    )
    def read_current_publication(
        event_id: uuid.UUID, organizer_id: OrganizerId, session: DbSession
    ) -> PublicationOut:
        """The event's current publication (the latest one) and its complete plan."""
        ref = EventRef(organizer_id, event_id)
        publication = get_current_publication(session, ref)
        if publication is None:
            raise NotFoundError(
                "No plan is published for this event.", details={"reason": NO_PUBLISHED_PLAN}
            )
        plan = get_plan(session, ref, publication.plan_id)
        return PublicationOut(
            publication=PublicationMetaOut.from_publication(publication),
            plan=PlanOut.from_details(plan_details(session, plan)),
        )

    @router.post(
        "/events/{event_id}/publications",
        status_code=HTTPStatus.CREATED,
        response_model=PublicationOut,
        responses={
            HTTPStatus.UNAUTHORIZED: _UNAUTHORIZED,
            HTTPStatus.NOT_FOUND: _error("No such event for this organizer, or no such plan."),
            HTTPStatus.CONFLICT: _error(
                "Revision mismatch, archived event, or stale plan without acknowledgement."
            ),
        },
    )
    def create_publication(
        event_id: uuid.UUID, body: PublicationCreate, organizer_id: OrganizerId, session: DbSession
    ) -> PublicationOut:
        """Publish a stored plan; the returned event_revision is the new event revision."""
        ref = EventRef(organizer_id, event_id)
        publication = publish_plan(
            session,
            ref,
            body.expected_revision,
            body.plan_id,
            acknowledge_stale=body.acknowledge_stale,
        )
        plan = get_plan(session, ref, publication.plan_id)
        return PublicationOut(
            publication=PublicationMetaOut.from_publication(publication),
            plan=PlanOut.from_details(plan_details(session, plan)),
        )

    return router
