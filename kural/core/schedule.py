"""Queue and schedule definitions shared by the worker, beat and the API dispatcher.

Pure data (no settings, no secrets), so ``celery beat`` can import it without holding any
configuration beyond the broker URL (audit K-01).
"""

from __future__ import annotations

MAINTENANCE_QUEUE = "maintenance"

# Tasks that touch many tables (retention, account erasure). They are consumed only by
# the maintenance worker, whose database role the browser worker does not have.
MAINTENANCE_TASKS: tuple[str, ...] = (
    "kural.cleanup_receipts",
    "kural.delete_user",
    "kural.sweep_deletions",
    "kural.publish_audit_head",
)

BEAT_SCHEDULE: dict[str, dict[str, object]] = {
    "purge-expired": {
        "task": "kural.cleanup_receipts",
        "schedule": 300.0,
        "options": {"queue": MAINTENANCE_QUEUE},
    },
    # Publish the audit head every 10 minutes (K-07): what a cut-off tail is measured against.
    "publish-audit-head": {
        "task": "kural.publish_audit_head",
        "schedule": 600.0,
        "options": {"queue": MAINTENANCE_QUEUE},
    },
    "sweep-deletions": {
        "task": "kural.sweep_deletions",
        "schedule": 300.0,
        "options": {"queue": MAINTENANCE_QUEUE},
    },
}
