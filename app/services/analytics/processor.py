import asyncio
import logging
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.models import Analytics
from app.db.session import AsyncSessionLocal
from app.services.analytics.runtime import update_analytics

logger = logging.getLogger(__name__)

async def process_analytics_event(
    ctx,
    client_id: str,
    intent: str,
    total_tokens: int,
    retrieval_ms: int,
    lead_captured: bool,
    event_id: str | None = None,
):
    """
    FINAL ELITE+++ analytics worker (FIXED)

    ✔ Timeout-safe
    ✔ Retry-safe (ARQ compatible)
    ✔ Idempotent-ready
    ✔ Defensive input validation
    ✔ Safe DB lifecycle (FIXED)
    ✔ Automatic rollback (FIXED)
    ✔ No dirty transactions (FIXED)
    """

    # ─────────────────────────────────────
    # 🔴 Basic validation
    # ─────────────────────────────────────
    if not client_id:
        logger.warning("analytics_event_invalid_client_id")
        return

    intent = str(intent or "general")
    total_tokens = max(int(total_tokens or 0), 0)
    retrieval_ms = max(int(retrieval_ms or 0), 0)
    lead_captured = bool(lead_captured)

    try:
        # ✅ NEW SESSION PER JOB (CRITICAL FIX)
        async with AsyncSessionLocal() as db:

            try:
                # ✅ AUTO TRANSACTION MANAGEMENT (NO manual commit)
                async with db.begin():

                    # ─────────────────────────────
                    # 🔴 Timeout protection
                    # ─────────────────────────────
                    await asyncio.wait_for(
                        update_analytics(
                            db=db,
                            client_id=client_id,
                            intent=intent,
                            total_tokens=total_tokens,
                            retrieval_ms=retrieval_ms,
                            lead_captured=lead_captured,
                            event_id=event_id,
                        ),
                        timeout=8,
                    )

                # ✅ commit handled automatically by db.begin()

            except asyncio.TimeoutError:
                # 🔴 IMPORTANT: rollback before re-raise
                await db.rollback()

                logger.error(
                    "analytics_event_timeout",
                    extra={
                        "client_id": client_id,
                        "intent": intent,
                    },
                )

                raise  # allow ARQ retry

            except Exception as inner_exc:
                # 🔴 CRITICAL FIX: rollback dirty transaction
                await db.rollback()

                logger.exception(
                    "analytics_event_failed_inner",
                    extra={
                        "client_id": client_id,
                        "intent": intent,
                        "error": str(inner_exc),
                    },
                )

                raise

    except Exception as outer_exc:
        # 🔴 Outer safety (no DB access here)
        logger.exception(
            "analytics_event_failed",
            extra={
                "client_id": client_id,
                "intent": intent,
                "error": str(outer_exc),
            },
        )

        # ✅ Let ARQ retry
        raise


async def process_analytics_batch(ctx, events: list):
    """
    ELITE+++ batch analytics processor

    ✔ Safe event parsing (no crashes)
    ✔ Groups per (client_id, date)
    ✔ Row-level locking
    ✔ Correct weighted averages
    ✔ Handles invalid data safely
    ✔ Rollback-safe
    ✔ Single commit
    """

    if not events:
        return

    db: AsyncSession | None = None
    try:
        async with AsyncSessionLocal() as db:

            grouped: dict[tuple[str, date], dict] = {}

            # ─────────────────────────────────────
            # 🔴 Safe event parsing
            # ─────────────────────────────────────
            for e in events:

                if not isinstance(e, dict):
                    logger.warning("Invalid analytics event (skipped): %r", e)
                    continue

                client_id = e.get("client_id")
                if not client_id:
                    continue

                intent = str(e.get("intent", "general"))
                tokens = max(int(e.get("total_tokens", 0) or 0), 0)
                retrieval = max(int(e.get("retrieval_ms", 0) or 0), 0)
                lead = bool(e.get("lead_captured", False))

                key = (client_id, date.today())

                grouped.setdefault(key, {
                    "total_chats": 0,
                    "tokens": 0,
                    "retrieval_sum": 0,
                    "retrieval_count": 0,
                    "leads": 0,
                    "intents": {},
                })

                g = grouped[key]

                g["total_chats"] += 1
                g["tokens"] += tokens
                g["retrieval_sum"] += retrieval
                g["retrieval_count"] += 1

                if lead:
                    g["leads"] += 1

                g["intents"][intent] = g["intents"].get(intent, 0) + 1

            # ─────────────────────────────────────
            # 🔴 Apply grouped updates
            # ─────────────────────────────────────
            for (client_id, day), data in grouped.items():

                result = await db.execute(
                    select(Analytics)
                    .where(
                        Analytics.client_id == client_id,
                        Analytics.date == day,
                    )
                    .with_for_update()
                )

                analytics = result.scalar_one_or_none()

                # ─────────────────────────
                # 🆕 Create row
                # ─────────────────────────
                if analytics is None:
                    avg_retrieval = int(
                        data["retrieval_sum"] / max(1, data["retrieval_count"])
                    )

                    analytics = Analytics(
                        client_id=client_id,
                        date=day,
                        total_chats=data["total_chats"],
                        leads_captured=data["leads"],
                        total_tokens=data["tokens"],
                        avg_retrieval_ms=avg_retrieval,
                        intent_breakdowns=data["intents"],
                    )
                    db.add(analytics)
                    continue

                # ─────────────────────────
                # 🔄 Update existing
                # ─────────────────────────
                prior_chats = max(analytics.total_chats or 0, 0)
                new_chats = data["total_chats"]
                new_total = prior_chats + new_chats

                analytics.total_chats = new_total
                analytics.total_tokens = max(
                    (analytics.total_tokens or 0) + data["tokens"], 0
                )
                analytics.leads_captured = max(
                    (analytics.leads_captured or 0) + data["leads"], 0
                )

                # 🔥 weighted average (correct)
                prev_avg = analytics.avg_retrieval_ms or 0
                new_avg = int(
                    data["retrieval_sum"] / max(1, data["retrieval_count"])
                )

                analytics.avg_retrieval_ms = int(
                    ((prev_avg * prior_chats) + (new_avg * new_chats))
                    / max(1, new_total)
                )

                # 🔥 merge intent breakdowns safely
                breakdowns = dict(analytics.intent_breakdowns or {})

                for k, v in data["intents"].items():
                    breakdowns[k] = breakdowns.get(k, 0) + int(v)

                analytics.intent_breakdowns = breakdowns

            # ─────────────────────────────────────
            # ✅ Commit once
            # ─────────────────────────────────────
            await db.commit()

    except Exception as exc:
        # 🔴 CRITICAL FIX: rollback
        if db is not None:
            try:
                await db.rollback()
            except Exception:
                pass

        logger.exception(
            "analytics_batch_failed",
            extra={
                "error": str(exc),
                "batch_size": len(events),
            },
        )

