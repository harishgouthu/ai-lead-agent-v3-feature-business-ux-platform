"""CSV export utilities for leads."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence

from app.db.models import Lead


LEAD_HEADERS = ["id", "name", "phone", "email", "requirement", "status", "captured_at"]


def export_leads_to_csv(leads: Sequence[Lead]) -> str:
    """Serialize lead rows to CSV string."""
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(LEAD_HEADERS)
    for lead in leads:
        writer.writerow(
            [
                lead.id,
                lead.name,
                lead.phone,
                lead.email or "",
                lead.requirement,
                str(lead.status.value if hasattr(lead.status, "value") else lead.status),
                lead.captured_at.isoformat(),
            ]
        )
    return stream.getvalue()
