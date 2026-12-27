"""Subscription plans, server-side entitlement enforcement, usage metering, and test-mode billing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import secrets
from typing import Any, Optional

from .database import (
    DEFAULT_PLAN_CATALOG,
    _fetchall,
    _fetchone,
    _sql,
    get_db_connection,
    get_user_by_id,
    get_user_workspace_usage,
    is_postgres,
    seed_default_plans_if_missing,
    update_user_plan,
)

PLAN_ALIASES = {
    "pro": "researcher",
}

DEFAULT_WEBHOOK_TEST_SECRET = os.getenv("REFLOW_BILLING_WEBHOOK_SECRET", "reflow_test_webhook_secret")


def normalize_plan_id(plan_id: Optional[str]) -> str:
    raw = str(plan_id or "free").strip().lower()
    raw = PLAN_ALIASES.get(raw, raw)
    return raw if raw in ("free", "student", "researcher") else "free"


def current_period_key(dt: Optional[datetime] = None) -> str:
    now = dt or datetime.now(timezone.utc)
    return now.strftime("%Y-%m")


def _period_bounds(dt: Optional[datetime] = None) -> tuple[str, str]:
    now = dt or datetime.now(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start.isoformat(), end.isoformat()


def _load_env_plan_overrides() -> dict:
    raw = (os.getenv("REFLOW_PLANS_JSON") or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def list_plans() -> list[dict]:
    seed_default_plans_if_missing()
    conn = get_db_connection()
    rows = _fetchall(
        conn,
        "SELECT * FROM subscription_plans WHERE is_active = 1 ORDER BY price_inr ASC, id ASC",
    )
    conn.close()

    overrides = _load_env_plan_overrides()
    plans = []
    for row in rows:
        pid = row["id"]
        limits = json.loads(row["limits_json"])
        features = json.loads(row["features_json"])
        price_inr = int(row["price_inr"])
        name = row["name"]
        if pid in overrides and isinstance(overrides[pid], dict):
            ov = overrides[pid]
            if "price_inr" in ov:
                price_inr = int(ov["price_inr"])
            if "name" in ov:
                name = str(ov["name"])
            if isinstance(ov.get("limits"), dict):
                limits.update(ov["limits"])
            if isinstance(ov.get("features"), list):
                features = ov["features"]
        plans.append({
            "id": pid,
            "name": name,
            "price_inr": price_inr,
            "price_display": f"₹{price_inr}/month",
            "currency": row.get("currency") or "INR",
            "billing_interval": row.get("billing_interval") or "monthly",
            "limits": limits,
            "features": features,
            # Legacy compatibility mirrors
            "max_projects": limits.get("max_projects"),
            "max_papers": limits.get("max_papers"),
        })
    return plans


def get_plan_config(plan_id: Optional[str]) -> dict:
    norm = normalize_plan_id(plan_id)
    for p in list_plans():
        if p["id"] == norm:
            return p
    spec = DEFAULT_PLAN_CATALOG[norm]
    return {
        **spec,
        "price_display": f"₹{spec['price_inr']}/month",
        "max_projects": spec["limits"].get("max_projects"),
        "max_papers": spec["limits"].get("max_papers"),
    }


def configure_plan(plan_id: str, price_inr: Optional[int] = None, limits: Optional[dict] = None, features: Optional[list] = None) -> dict:
    norm = normalize_plan_id(plan_id)
    current = get_plan_config(norm)
    next_price = int(price_inr) if price_inr is not None else int(current["price_inr"])
    next_limits = {**current["limits"], **(limits or {})}
    next_features = features if features is not None else current["features"]

    conn = get_db_connection()
    conn.execute(
        _sql("""
            UPDATE subscription_plans
            SET price_inr = ?, limits_json = ?, features_json = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """),
        (next_price, json.dumps(next_limits), json.dumps(next_features), norm),
    )
    conn.commit()
    conn.close()
    return get_plan_config(norm)


def ensure_user_subscription(user_id: int) -> dict:
    conn = get_db_connection()
    row = _fetchone(conn, "SELECT * FROM subscriptions WHERE user_id = ?", (user_id,))
    user = get_user_by_id(user_id)
    user_plan = normalize_plan_id(user.get("plan") if user else "free")
    p_start, p_end = _period_bounds()

    if not row:
        conn.execute(
            _sql("""
                INSERT INTO subscriptions
                (user_id, plan_id, status, billing_period, provider, provider_subscription_id, current_period_start, current_period_end, cancel_at_period_end)
                VALUES (?, ?, 'active', 'monthly', 'mock_test', '', ?, ?, 0)
            """),
            (user_id, user_plan, p_start, p_end),
        )
        conn.commit()
        row = _fetchone(conn, "SELECT * FROM subscriptions WHERE user_id = ?", (user_id,))
    else:
        # Advance lapsed monthly period and honor cancel_at_period_end automatically
        try:
            period_end_dt = datetime.fromisoformat(row["current_period_end"])
            if period_end_dt <= datetime.now(timezone.utc):
                next_plan = "free" if row.get("cancel_at_period_end") else normalize_plan_id(row.get("plan_id"))
                next_cancel = 0
                conn.execute(
                    _sql("""
                        UPDATE subscriptions
                        SET plan_id = ?, status = 'active', current_period_start = ?, current_period_end = ?,
                            cancel_at_period_end = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE user_id = ?
                    """),
                    (next_plan, p_start, p_end, next_cancel, user_id),
                )
                conn.commit()
                update_user_plan(user_id, next_plan, status="active", billing_period="monthly", renewal_date=p_end)
                row = _fetchone(conn, "SELECT * FROM subscriptions WHERE user_id = ?", (user_id,))
        except Exception:
            pass
    conn.close()
    row["plan_id"] = normalize_plan_id(row.get("plan_id"))
    row["cancel_at_period_end"] = bool(row.get("cancel_at_period_end"))
    return row


def get_monthly_usage(user_id: int, period_key: Optional[str] = None) -> dict:
    pkey = period_key or current_period_key()
    conn = get_db_connection()
    row = _fetchone(
        conn,
        "SELECT * FROM usage_records WHERE user_id = ? AND period_key = ?",
        (user_id, pkey),
    )
    if not row:
        conn.execute(
            _sql("""
                INSERT INTO usage_records (user_id, period_key, extractions_used, analyses_used, comparisons_used, ai_tokens_used, estimated_cost_usd)
                VALUES (?, ?, 0, 0, 0, 0, 0.0)
            """),
            (user_id, pkey),
        )
        conn.commit()
        row = _fetchone(
            conn,
            "SELECT * FROM usage_records WHERE user_id = ? AND period_key = ?",
            (user_id, pkey),
        )
    conn.close()
    return {
        "period_key": pkey,
        "extractions_used": int(row.get("extractions_used") or 0),
        "analyses_used": int(row.get("analyses_used") or 0),
        "comparisons_used": int(row.get("comparisons_used") or 0),
        "ai_tokens_used": int(row.get("ai_tokens_used") or 0),
        "estimated_cost_usd": round(float(row.get("estimated_cost_usd") or 0.0), 6),
    }


def get_subscription_snapshot(user_id: int) -> dict:
    sub = ensure_user_subscription(user_id)
    plan_cfg = get_plan_config(sub["plan_id"])
    storage_usage = get_user_workspace_usage(user_id)
    monthly = get_monthly_usage(user_id)
    limits = plan_cfg["limits"]

    def _remaining(used: int, cap: Optional[int]) -> Optional[int]:
        return None if cap is None else max(0, int(cap) - int(used))

    usage = {
        **storage_usage,
        **monthly,
        "projects_remaining": _remaining(storage_usage["projects_used"], limits.get("max_projects")),
        "papers_remaining": _remaining(storage_usage["papers_used"], limits.get("max_papers")),
        "extractions_remaining": _remaining(monthly["extractions_used"], limits.get("max_extractions_per_month")),
        "analyses_remaining": _remaining(monthly["analyses_used"], limits.get("max_analyses_per_month")),
    }
    return {
        "subscription": sub,
        "plan": plan_cfg,
        "usage": usage,
        "available_plans": list_plans(),
    }


def check_feature_entitlement(user: dict, feature_flag: str, upgrade_hint: str) -> dict:
    snap = get_subscription_snapshot(user["id"])
    plan = snap["plan"]
    allowed = bool(plan["limits"].get(feature_flag, False))
    if not allowed:
        raise EntitlementError(
            message=upgrade_hint,
            code="feature_not_included",
            current_plan=plan["id"],
            required_feature=feature_flag,
        )
    return snap


def check_and_consume_usage(
    user_id: int,
    action: str,
    amount: int = 1,
    idempotency_key: Optional[str] = None,
    ai_tokens: int = 0,
    estimated_cost_usd: float = 0.0,
) -> dict:
    """
    Atomically checks subscription quota for 'extraction' or 'analysis' or 'comparison',
    honoring idempotency keys so retried requests never consume quota twice.
    """
    snap = get_subscription_snapshot(user_id)
    limits = snap["plan"]["limits"]
    usage = snap["usage"]
    pkey = usage["period_key"]

    col_map = {
        "extraction": ("extractions_used", "max_extractions_per_month", "monthly automated extractions"),
        "analysis": ("analyses_used", "max_analyses_per_month", "monthly advanced analyses"),
        "comparison": ("comparisons_used", None, "paper comparisons"),
    }
    if action not in col_map:
        return usage

    col_name, limit_key, human_label = col_map[action]
    conn = get_db_connection()

    if idempotency_key:
        existing_evt = _fetchone(
            conn,
            "SELECT id FROM usage_events WHERE user_id = ? AND action = ? AND idempotency_key = ?",
            (user_id, action, idempotency_key),
        )
        if existing_evt:
            conn.close()
            return usage

    if limit_key:
        cap = limits.get(limit_key)
        used = int(usage.get(col_name) or 0)
        if cap is not None and used + amount > int(cap):
            conn.close()
            raise EntitlementError(
                message=(
                    f"{snap['plan']['name']} plan limit reached ({cap} {human_label}). "
                    f"Upgrade your plan in Settings to continue."
                ),
                code="quota_exceeded",
                current_plan=snap["plan"]["id"],
                required_feature=limit_key,
            )

    if idempotency_key:
        conn.execute(
            _sql("""
                INSERT INTO usage_events (user_id, action, idempotency_key, period_key, delta)
                VALUES (?, ?, ?, ?, ?)
            """),
            (user_id, action, idempotency_key, pkey, amount),
        )

    conn.execute(
        _sql(f"""
            UPDATE usage_records
            SET {col_name} = COALESCE({col_name}, 0) + ?,
                ai_tokens_used = COALESCE(ai_tokens_used, 0) + ?,
                estimated_cost_usd = COALESCE(estimated_cost_usd, 0.0) + ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND period_key = ?
        """),
        (amount, int(ai_tokens), float(estimated_cost_usd), user_id, pkey),
    )
    conn.commit()
    conn.close()
    return get_monthly_usage(user_id, period_key=pkey)


class EntitlementError(Exception):
    def __init__(self, message: str, code: str = "entitlement_required", current_plan: str = "free", required_feature: str = ""):
        super().__init__(message)
        self.message = message
        self.code = code
        self.current_plan = current_plan
        self.required_feature = required_feature


class BasePaymentProvider:
    name = "base"

    def create_checkout(self, user: dict, plan_cfg: dict, idempotency_key: str) -> dict:
        raise NotImplementedError

    def verify_signature(self, raw_body: bytes, signature: str) -> bool:
        raise NotImplementedError


class MockTestPaymentProvider(BasePaymentProvider):
    """Test-mode payment provider supporting signed webhooks and idempotent checkout."""

    name = "mock_test"

    def __init__(self, webhook_secret: Optional[str] = None):
        self.webhook_secret = webhook_secret or DEFAULT_WEBHOOK_TEST_SECRET

    def create_checkout(self, user: dict, plan_cfg: dict, idempotency_key: str) -> dict:
        session_id = "chk_test_" + hashlib.sha256(
            f"{user['id']}:{plan_cfg['id']}:{idempotency_key}".encode("utf-8")
        ).hexdigest()[:18]
        return {
            "provider": self.name,
            "mode": "test",
            "checkout_session_id": session_id,
            "amount_inr": int(plan_cfg["price_inr"]),
            "currency": "INR",
            "plan_id": plan_cfg["id"],
            "status": "completed" if plan_cfg["price_inr"] == 0 else "pending_confirmation",
        }

    def sign_payload(self, raw_body: bytes) -> str:
        return hmac.new(
            self.webhook_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()

    def verify_signature(self, raw_body: bytes, signature: str) -> bool:
        if not signature:
            return False
        expected = self.sign_payload(raw_body)
        cleaned = signature.replace("sha256=", "").strip()
        return hmac.compare_digest(expected, cleaned)


def get_payment_provider() -> BasePaymentProvider:
    return MockTestPaymentProvider()


def apply_subscription_change(
    user_id: int,
    target_plan_id: str,
    status: str = "active",
    provider: str = "mock_test",
    provider_subscription_id: str = "",
    cancel_at_period_end: bool = False,
) -> dict:
    """
    Applies subscription plan upgrades, downgrades, or cancellations cleanly.
    Never deletes existing saved papers or research projects when downgrading.
    """
    norm_plan = normalize_plan_id(target_plan_id)
    ensure_user_subscription(user_id)
    p_start, p_end = _period_bounds()

    conn = get_db_connection()
    conn.execute(
        _sql("""
            UPDATE subscriptions
            SET plan_id = ?, status = ?, provider = ?, provider_subscription_id = ?,
                current_period_start = ?, current_period_end = ?, cancel_at_period_end = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
        """),
        (
            norm_plan,
            status,
            provider,
            provider_subscription_id,
            p_start,
            p_end,
            1 if cancel_at_period_end else 0,
            user_id,
        ),
    )
    conn.commit()
    conn.close()
    updated_user = update_user_plan(
        user_id=user_id,
        plan=norm_plan,
        status=status,
        billing_period="monthly",
        renewal_date=p_end,
    )
    snap = get_subscription_snapshot(user_id)
    return {
        "user": updated_user,
        **snap,
    }


def start_test_checkout(user: dict, target_plan_id: str, idempotency_key: Optional[str] = None, auto_confirm: bool = True) -> dict:
    norm_plan = normalize_plan_id(target_plan_id)
    plan_cfg = get_plan_config(norm_plan)
    idem = (idempotency_key or "").strip() or f"auto_{user['id']}_{norm_plan}_{secrets.token_hex(6)}"
    event_id = f"checkout:{user['id']}:{idem}"

    conn = get_db_connection()
    existing_evt = _fetchone(conn, "SELECT payload_json FROM payment_events WHERE event_id = ?", (event_id,))
    if existing_evt:
        conn.close()
        snap = get_subscription_snapshot(user["id"])
        return {
            "idempotent_replay": True,
            "checkout": json.loads(existing_evt["payload_json"]),
            **snap,
        }

    provider = get_payment_provider()
    checkout = provider.create_checkout(user, plan_cfg, idem)

    if auto_confirm or norm_plan == "free":
        checkout["status"] = "completed"
        apply_subscription_change(
            user_id=user["id"],
            target_plan_id=norm_plan,
            status="active",
            provider=provider.name,
            provider_subscription_id=checkout["checkout_session_id"],
            cancel_at_period_end=False,
        )

    conn.execute(
        _sql("""
            INSERT INTO payment_events (event_id, user_id, provider, event_type, payload_json, status)
            VALUES (?, ?, ?, 'checkout', ?, ?)
        """),
        (event_id, user["id"], provider.name, json.dumps(checkout), checkout["status"]),
    )
    conn.commit()
    conn.close()
    snap = get_subscription_snapshot(user["id"])
    return {
        "idempotent_replay": False,
        "checkout": checkout,
        "user": get_user_by_id(user["id"]),
        **snap,
    }


def process_billing_webhook(raw_body: bytes, signature: str) -> dict:
    provider = get_payment_provider()
    if not provider.verify_signature(raw_body, signature):
        raise ValueError("Invalid payment webhook signature.")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"Malformed JSON webhook payload: {exc}")

    event_id = str(payload.get("event_id") or "").strip()
    event_type = str(payload.get("event_type") or "").strip()
    user_id = payload.get("user_id")
    plan_id = normalize_plan_id(payload.get("plan_id"))
    if not event_id or not event_type or not user_id:
        raise ValueError("Webhook requires event_id, event_type, and user_id.")

    conn = get_db_connection()
    dup = _fetchone(conn, "SELECT id, status FROM payment_events WHERE event_id = ?", (event_id,))
    if dup:
        conn.close()
        return {"processed": True, "duplicate_ignored": True, "event_id": event_id}

    if event_type in ("subscription.activated", "invoice.paid"):
        apply_subscription_change(
            user_id=int(user_id),
            target_plan_id=plan_id,
            status="active",
            provider=provider.name,
            provider_subscription_id=str(payload.get("provider_subscription_id") or ""),
            cancel_at_period_end=False,
        )
    elif event_type == "subscription.canceled":
        apply_subscription_change(
            user_id=int(user_id),
            target_plan_id=plan_id,
            status="canceled",
            provider=provider.name,
            provider_subscription_id=str(payload.get("provider_subscription_id") or ""),
            cancel_at_period_end=True,
        )
    elif event_type == "invoice.payment_failed":
        apply_subscription_change(
            user_id=int(user_id),
            target_plan_id=plan_id,
            status="past_due",
            provider=provider.name,
            provider_subscription_id=str(payload.get("provider_subscription_id") or ""),
            cancel_at_period_end=False,
        )

    conn.execute(
        _sql("""
            INSERT INTO payment_events (event_id, user_id, provider, event_type, payload_json, status)
            VALUES (?, ?, ?, ?, ?, 'processed')
        """),
        (event_id, int(user_id), provider.name, event_type, json.dumps(payload)),
    )
    conn.commit()
    conn.close()
    return {"processed": True, "duplicate_ignored": False, "event_id": event_id, "event_type": event_type}


def cancel_user_subscription(user_id: int, immediate: bool = False) -> dict:
    sub = ensure_user_subscription(user_id)
    if immediate or sub["plan_id"] == "free":
        return apply_subscription_change(
            user_id=user_id,
            target_plan_id="free",
            status="active",
            provider=sub.get("provider") or "mock_test",
            provider_subscription_id=sub.get("provider_subscription_id") or "",
            cancel_at_period_end=False,
        )
    return apply_subscription_change(
        user_id=user_id,
        target_plan_id=sub["plan_id"],
        status="canceled",
        provider=sub.get("provider") or "mock_test",
        provider_subscription_id=sub.get("provider_subscription_id") or "",
        cancel_at_period_end=True,
    )
