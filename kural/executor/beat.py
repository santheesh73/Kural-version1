"""Entry point for ``celery -A kural.executor.beat beat``.

The scheduler only enqueues task names. It needs the broker URL and nothing else: no
database, no keys, no Settings (audit K-01), so it cannot be a stepping stone to anything.
"""

from __future__ import annotations

import os

from celery import Celery

from kural.core.schedule import BEAT_SCHEDULE
from kural.core.urls import with_password

# The broker password is a separate variable so one env file works for any host (K-09).
celery_app = Celery(
    "kural", broker=with_password(os.environ["REDIS_URL"], os.environ.get("REDIS_PASSWORD", ""))
)
celery_app.conf.beat_schedule = BEAT_SCHEDULE
