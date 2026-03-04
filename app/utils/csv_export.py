# """CSV export utilities for leads."""
#
# from __future__ import annotations
#
# import csv
# import io
# from collections.abc import Sequence
#
# from app.db.models import Lead
#
#
# LEAD_HEADERS = ["id", "name", "phone", "email", "requirement", "status", "captured_at"]
#
#
# def export_leads_to_csv(leads: Sequence[Lead]) -> str:
#     """Serialize lead rows to CSV string."""
#     stream = io.StringIO()
#     writer = csv.writer(stream)
#     writer.writerow(LEAD_HEADERS)
#     for lead in leads:
#         writer.writerow(
#             [
#                 lead.id,
#                 lead.name,
#                 lead.phone,
#                 lead.email or "",
#                 lead.requirement,
#                 str(lead.status.value if hasattr(lead.status, "value") else lead.status),
#                 lead.captured_at.isoformat(),
#             ]
#         )
#     return stream.getvalue()


from __future__ import annotations

"""
utils/csv_export.py — Lead CSV Export Utility

Serializes Lead model rows to a RFC 4180-compliant CSV string.

Used by:
  routers/leads.py → export_leads_csv endpoint

Design decisions:
  - `source` and `notes` added to headers (were missing)
  - `.value` always available on SQLAlchemy enum columns — no hasattr guard
  - Timestamps exported in ISO 8601 UTC format with 'Z' suffix for clarity
  - None guards on all nullable fields
  - Returns (csv_string, row_count) so caller can set X-Export-Truncated header
    without re-counting
"""

import csv
import io
import logging
from collections.abc import Sequence

from app.db.models import Lead

logger = logging.getLogger(__name__)

LEAD_HEADERS = [
    "id",
    "name",
    "phone",
    "email",
    "requirement",
    "source",
    "status",
    "captured_at",
    "notes",
]


def export_leads_to_csv(leads: Sequence[Lead]) -> tuple[str, int]:
    """
    Serialize a sequence of Lead rows to a CSV string.

    Returns:
        (csv_string, row_count) — content ready for Response(media_type="text/csv")
        and the number of data rows written (excludes header).

    Notes:
        - All enum fields use .value (SQLAlchemy always returns enum objects)
        - Nullable fields (email, notes) default to empty string
        - Timestamps formatted as ISO 8601 UTC ("2024-01-15T10:30:00Z")
        - Empty sequence returns header-only CSV (not an error)
    """
    stream = io.StringIO()
    writer = csv.writer(stream, quoting=csv.QUOTE_MINIMAL)
    writer.writerow(LEAD_HEADERS)

    row_count = 0
    for lead in leads:
        captured_at = (
            lead.captured_at.strftime("%Y-%m-%dT%H:%M:%SZ")
            if lead.captured_at
            else ""
        )
        writer.writerow([
            lead.id,
            lead.name,
            lead.phone,
            lead.email or "",
            lead.requirement,
            lead.source.value,
            lead.status.value,
            captured_at,
            lead.notes or "",
        ])
        row_count += 1

    logger.debug("CSV export serialized %d lead rows.", row_count)
    return stream.getvalue(), row_count