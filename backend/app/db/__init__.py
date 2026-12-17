"""Database layer: declarative base, engine and session construction.

Nothing here creates an engine at import time. Engines and session factories
are built per application by ``app.main.create_app`` and stored on
``app.state``; Alembic builds its own engine from the same settings.
"""
