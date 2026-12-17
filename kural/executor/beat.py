"""Entry point for ``celery -A kural.executor.beat beat``.

The scheduler only enqueues task names. It needs the broker URL and nothing else: no
database, no keys, no Settings (audit K-01), so it cannot be a stepping stone to anything.
"""

from __future__ import annotations

import os

from celery import Celery

from kural.core.schedule import BEAT_SCHEDULE

celery_app = Celery("kural", broker=os.environ["REDIS_URL"])
celery_app.conf.beat_schedule = BEAT_SCHEDULE
