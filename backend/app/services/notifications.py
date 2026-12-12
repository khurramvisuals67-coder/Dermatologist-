"""Doctor/admin dashboard notifications (in-app only; no WhatsApp/SMS/email in this phase)."""
from datetime import datetime


def create_notification(c, *, ntype: str, title: str, message: str, patient_id=None, appointment_id=None,
                        plan_id=None, due_at: datetime | None = None, dedupe_key: str | None = None):
    """Insert a notification. A repeated dedupe_key is silently ignored (idempotent)."""
    row = c.execute(
        """insert into notifications
             (notification_type, title, message, patient_id, appointment_id, treatment_plan_id, due_at, dedupe_key, delivery_status)
           values (%s,%s,%s,%s,%s,%s,%s,%s,'sent')
           on conflict (dedupe_key) do nothing
           returning id""",
        (ntype, title, message, patient_id, appointment_id, plan_id, due_at, dedupe_key),
    ).fetchone()
    return row["id"] if row else None
