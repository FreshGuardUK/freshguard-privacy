"""AI settings, budget enforcement, approval checks and usage accounting.

Content generation itself (Phase 5) is not implemented yet; this module provides
the controls that must exist before any provider is wired in, and the ledger
the dashboard displays.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wmi import secrets
from wmi.models import AiUsage, AppSetting

SETTINGS_KEY = "ai"

# USD per million tokens (input, output). Editable via settings; costs computed
# from this table are always labelled as estimates.
DEFAULT_PRICING: dict[str, dict[str, list[float]]] = {
    "anthropic": {
        "claude-opus-5-5": [4.00, 20.00],
        "claude-sonnet-5-5": [2.00, 10.00],
        "claude-haiku-5-5": [0.10, 0.50],
    },
    "openai": {},
    "openrouter": {},
}
PROVIDERS = ("anthropic", "openai", "openrouter")


class AiGuardError(RuntimeError):
    """Raised when an AI operation is not permitted. Message is user-facing."""


@dataclass
class AiSettings:
    enabled: bool = False
    provider: str = "anthropic"
    model: str = "claude-opus-5-5"
    monthly_budget_usd: float = 10.0
    max_output_tokens: int = 4000
    pricing: dict[str, dict[str, list[float]]] = field(default_factory=lambda: DEFAULT_PRICING)

    @classmethod
    def load(cls, session: Session) -> "AiSettings":
        row = session.get(AppSetting, SETTINGS_KEY)
        data = dict(row.value) if row else {}
        allowed = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**allowed)

    def save(self, session: Session) -> None:
        row = session.get(AppSetting, SETTINGS_KEY)
        if row is None:
            row = AppSetting(key=SETTINGS_KEY, value={})
            session.add(row)
        row.value = asdict(self)


def key_name(provider: str) -> str:
    return f"ai_api_key_{provider}"


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def month_spend(session: Session, now: datetime | None = None) -> float:
    total = session.scalar(select(func.coalesce(func.sum(AiUsage.cost_usd), 0.0))
                           .where(AiUsage.created_at >= month_start(now)))
    return float(total or 0.0)


def estimate_cost(settings: AiSettings, input_tokens: int, output_tokens: int,
                  provider: str | None = None, model: str | None = None) -> float | None:
    prices = settings.pricing.get(provider or settings.provider, {}).get(model or settings.model)
    if not prices:
        return None
    return input_tokens / 1_000_000 * prices[0] + output_tokens / 1_000_000 * prices[1]


def check_operation(session: Session, *, operation: str, approved: bool, estimated_input_tokens: int,
                    settings: AiSettings | None = None) -> AiSettings:
    """Raise AiGuardError unless this operation may run. Returns the active settings."""
    settings = settings or AiSettings.load(session)
    if not settings.enabled:
        raise AiGuardError("AI features are disabled (Settings → AI). Monitoring does not need AI.")
    if settings.provider not in PROVIDERS:
        raise AiGuardError(f"Unknown AI provider '{settings.provider}'")
    if not secrets.has_secret(key_name(settings.provider)):
        raise AiGuardError(f"No API key stored for provider '{settings.provider}'")
    if not approved:
        raise AiGuardError(f"Operation '{operation}' requires explicit approval for this request")
    worst_case = estimate_cost(settings, estimated_input_tokens, settings.max_output_tokens)
    if worst_case is None:
        raise AiGuardError(f"No price configured for {settings.provider}/{settings.model}; "
                           "add one in Settings before use so spending can be controlled")
    remaining = settings.monthly_budget_usd - month_spend(session)
    if worst_case > remaining:
        raise AiGuardError(f"Estimated worst-case cost ${worst_case:.4f} exceeds remaining monthly budget "
                           f"${max(remaining, 0):.4f}")
    return settings


def record_usage(session: Session, *, provider: str, model: str, operation: str, input_tokens: int,
                 output_tokens: int, usage_exact: bool, settings: AiSettings, status: str = "ok",
                 error: str | None = None) -> AiUsage:
    cost = estimate_cost(settings, input_tokens, output_tokens, provider, model) or 0.0
    row = AiUsage(provider=provider, model=model, operation=operation, input_tokens=input_tokens,
                  output_tokens=output_tokens, cost_usd=cost, usage_exact=usage_exact, cost_estimated=True,
                  status=status, error=error)
    session.add(row)
    return row


def usage_summary(session: Session) -> dict[str, Any]:
    settings = AiSettings.load(session)
    start = month_start()
    rows = session.execute(
        select(AiUsage.provider, AiUsage.model, func.count(), func.sum(AiUsage.input_tokens),
               func.sum(AiUsage.output_tokens), func.sum(AiUsage.cost_usd))
        .where(AiUsage.created_at >= start).group_by(AiUsage.provider, AiUsage.model)
    ).all()
    spend = month_spend(session)
    return {
        "enabled": settings.enabled,
        "provider": settings.provider,
        "model": settings.model,
        "monthly_budget_usd": settings.monthly_budget_usd,
        "month_start": start.isoformat(),
        "month_spend_usd": round(spend, 6),
        "remaining_budget_usd": round(max(settings.monthly_budget_usd - spend, 0.0), 6),
        "cost_is_estimate": True,
        "by_model": [{"provider": p, "model": m, "requests": int(n), "input_tokens": int(i or 0),
                      "output_tokens": int(o or 0), "cost_usd": round(float(c or 0), 6)} for p, m, n, i, o, c in rows],
        "requests_this_month": sum(int(r[2]) for r in rows),
        "keys_configured": {p: secrets.has_secret(key_name(p)) for p in PROVIDERS},
        "secret_store": secrets.backend_name(),
        "generation_available": False,
        "generation_note": "AI content generation is planned for Phase 5 and is not implemented in this version.",
    }
