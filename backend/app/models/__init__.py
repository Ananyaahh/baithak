"""Domain models (docs/database-design.md §6).

Importing this package registers every table on ``Base.metadata``; Alembic's
``env.py`` relies on that.
"""

from app.models.constraint import SeatingConstraint
from app.models.event import Event, Organizer
from app.models.gamification import GamificationAchievement
from app.models.guest import Guest, Household, HouseholdMember
from app.models.optimization import InputSnapshot, OptimizationRun, OptimizationRunBaseline
from app.models.plan import Assignment, PlanMetric, SeatingPlan
from app.models.preference import GuestPreference
from app.models.publication import PlanPublication
from app.models.venue import Venue, VenueTable, Zone

# Registers the before_flush guard for immutable history (design §10.1).
from app.models import immutability as _immutability  # noqa: F401  # isort: skip

__all__ = [
    "Assignment",
    "Event",
    "GamificationAchievement",
    "Guest",
    "GuestPreference",
    "Household",
    "HouseholdMember",
    "InputSnapshot",
    "OptimizationRun",
    "OptimizationRunBaseline",
    "Organizer",
    "PlanMetric",
    "PlanPublication",
    "SeatingConstraint",
    "SeatingPlan",
    "Venue",
    "VenueTable",
    "Zone",
]
