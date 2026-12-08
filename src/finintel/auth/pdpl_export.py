"""PDPL Law 91/2025/QH15 personal data export aggregation, redaction, and erasure dispatch."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from finintel.auth._store import AppStoreProtocol
from finintel.domain.compliance import DEFAULT_DATA_DELETION_POLICY

EXPORT_FILENAME = "finintel-personal-data-export.json"
EXPORT_CONTENT_DISPOSITION = f'attachment; filename="{EXPORT_FILENAME}"'
_NOTIFICATION_BATCH_SIZE = 500


def _iso(dt: datetime | date | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _redact_push_token_suffix(token: str) -> str:
    cleaned = token.strip()
    if not cleaned:
        return ""
    if len(cleaned) >= 6:
        return cleaned[-6:]
    return "*" * len(cleaned)


def _resolve_store(state: Any, *, resolver_attr: str, store_attr: str) -> Any | None:
    resolver = getattr(state, resolver_attr, None)
    if callable(resolver):
        return resolver()
    return getattr(state, store_attr, None)


def _fetch_all_notifications(alert_store: Any, user_id: UUID) -> list[Any]:
    rows: list[Any] = []
    offset = 0
    while True:
        batch, total, _ = alert_store.list_notifications(
            user_id,
            unread_only=False,
            limit=_NOTIFICATION_BATCH_SIZE,
            offset=offset,
        )
        if not batch:
            break
        rows.extend(batch)
        offset += len(batch)
        if offset >= total:
            break
    return rows


def build_pdpl_export_payload(
    *,
    user_id: UUID,
    app_store: AppStoreProtocol,
    alert_store: Any | None = None,
    private_credit_store: Any | None = None,
    api_gateway_store: Any | None = None,
    quota_guard: Any | None = None,
    hitl_store: Any | None = None,
    forensic_agent_store: Any | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Assemble strict allowlisted, non-truncated PDPL 91/2025 JSON export for ``user_id``."""
    db_user = app_store.get_user_by_id(user_id)
    if db_user is None:
        raise LookupError("User not found for PDPL export.")

    ts = now or datetime.now(UTC)

    consents = [
        {
            "consent_id": str(c.consent_id),
            "purpose": c.purpose.value,
            "policy_version": c.policy_version,
            "granted": c.granted,
            "source_channel": c.source_channel,
            "recorded_at": _iso(c.recorded_at),
            "withdrawn_at": _iso(c.withdrawn_at),
        }
        for c in app_store.list_all_user_consents(user_id)
    ]

    sessions = [
        {
            "session_id": str(s.session_id),
            "device_label": s.device_label,
            "created_at": _iso(s.created_at),
            "last_seen_at": _iso(s.last_seen_at),
            "expires_at": _iso(s.expires_at),
            "max_expires_at": _iso(s.max_expires_at),
            "revoked_at": _iso(s.revoked_at),
        }
        for s in app_store.list_all_sessions_for_user(user_id)
    ]

    watchlists = [
        {
            "watchlist_id": str(w.watchlist_id),
            "name": w.name,
            "is_default": w.is_default,
            "items": list(w.items),
            "created_at": _iso(w.created_at),
            "updated_at": _iso(w.updated_at),
        }
        for w in app_store.list_watchlists(user_id)
    ]

    saved_screens = [
        {
            "screen_id": str(s.screen_id),
            "name": s.name,
            "filters_json": dict(s.filters_json),
            "created_at": _iso(s.created_at),
            "updated_at": _iso(s.updated_at),
        }
        for s in app_store.list_saved_screens(user_id)
    ]

    analyst_notes = [
        {
            "note_id": str(n.note_id),
            "ticker": n.ticker,
            "period_end_date": _iso(n.period_end_date),
            "title": n.title,
            "content": n.content,
            "created_at": _iso(n.created_at),
            "updated_at": _iso(n.updated_at),
        }
        for n in app_store.list_all_notes_for_user(user_id)
    ]

    handoff = app_store.get_handoff_state(user_id)
    handoff_payload = (
        {
            "route": handoff.route,
            "ticker": handoff.ticker,
            "tab": handoff.tab,
            "period": handoff.period,
            "scope": handoff.scope,
            "source_device": handoff.source_device,
            "updated_at": _iso(handoff.updated_at),
        }
        if handoff is not None
        else None
    )

    alert_subscriptions: list[dict[str, Any]] = []
    alert_push_devices: list[dict[str, Any]] = []
    user_notifications: list[dict[str, Any]] = []
    if alert_store is not None:
        sub = alert_store.get_subscription(user_id)
        if sub is not None:
            alert_subscriptions.append(
                {
                    "subscription_id": str(sub.subscription_id),
                    "watchlist_id": str(sub.watchlist_id) if sub.watchlist_id else None,
                    "event_types": [e.value for e in sub.event_types],
                    "in_app_enabled": sub.in_app_enabled,
                    "email_digest_enabled": sub.email_digest_enabled,
                    "email_frequency": sub.email_frequency,
                    "telegram_enabled": sub.telegram_enabled,
                    "telegram_chat_id": sub.telegram_chat_id,
                    "webhook_enabled": sub.webhook_enabled,
                    "webhook_url": sub.webhook_url,
                    "webhook_secret_configured": bool(sub.webhook_secret_hmac),
                    "merton_dtd_threshold": sub.merton_dtd_threshold,
                    "is_active": sub.is_active,
                    "push_enabled": sub.push_enabled,
                    "created_at": _iso(sub.created_at),
                    "updated_at": _iso(sub.updated_at),
                }
            )
        alert_push_devices = [
            {
                "device_id": str(d.device_id),
                "session_id": str(d.session_id) if d.session_id else None,
                "platform": d.platform,
                "device_label": d.device_label,
                "is_active": d.is_active,
                "token_suffix": _redact_push_token_suffix(d.expo_push_token),
                "configured": bool(d.expo_push_token),
                "created_at": _iso(d.created_at),
                "updated_at": _iso(d.updated_at),
            }
            for d in alert_store.list_push_devices(user_id, active_only=False)
        ]
        user_notifications = [
            {
                "notification_id": str(n.notification_id),
                "event_id": str(n.event_id) if n.event_id else None,
                "dedup_key": n.dedup_key,
                "ticker": n.ticker,
                "event_type": n.event_type.value,
                "severity": n.severity,
                "title_vi": n.title_vi,
                "company_url": n.company_url,
                "evidence": dict(n.evidence),
                "is_read": n.is_read,
                "read_at": _iso(n.read_at),
                "created_at": _iso(n.created_at),
            }
            for n in _fetch_all_notifications(alert_store, user_id)
        ]

    private_dossiers: list[dict[str, Any]] = []
    if private_credit_store is not None:
        private_dossiers = [
            {
                "dossier_id": str(d.dossier_id),
                "company_name": d.company_name,
                "tax_code": d.tax_code,
                "icb_code_level2": d.icb_code_level2,
                "statement_scope": d.statement_scope,
                "taxonomy_version": d.taxonomy_version,
                "unit_multiplier": d.unit_multiplier,
                "source_filename": d.source_filename,
                "source_sha256": d.source_sha256,
                "qg1_status": d.qg1_status,
                "qg1_report_json": dict(d.qg1_report_json),
                "periods": [p.isoformat() for p in d.periods],
                "latest_score_json": (
                    dict(d.latest_score_json)
                    if d.latest_score_json is not None
                    else None
                ),
                "retention_expires_at": _iso(d.retention_expires_at),
                "created_at": _iso(d.created_at),
                "updated_at": _iso(d.updated_at),
            }
            for d in private_credit_store.list_all_dossiers(user_id=user_id)
        ]

    api_keys: list[dict[str, Any]] = []
    b2b_webhooks: list[dict[str, Any]] = []
    api_key_usage_daily: list[dict[str, Any]] = []
    if api_gateway_store is not None:
        api_keys = [
            {
                "key_id": str(k.key_id),
                "name": k.name,
                "key_prefix": k.key_prefix,
                "scopes": list(k.scopes),
                "rate_limit_per_min": k.rate_limit_per_min,
                "daily_limit": k.daily_limit,
                "is_active": k.is_active,
                "last_used_at": _iso(k.last_used_at),
                "expires_at": _iso(k.expires_at),
                "revoked_at": _iso(k.revoked_at),
                "created_at": _iso(k.created_at),
                "updated_at": _iso(k.updated_at),
            }
            for k in api_gateway_store.list_api_keys(user_id)
        ]
        b2b_webhooks = [
            {
                "endpoint_id": str(w.endpoint_id),
                "label": w.label,
                "url": w.url,
                "webhook_secret_configured": bool(w.secret_hmac),
                "event_types": list(w.event_types),
                "is_active": w.is_active,
                "last_status": w.last_status,
                "last_error": w.last_error,
                "last_delivered_at": _iso(w.last_delivered_at),
                "created_at": _iso(w.created_at),
                "updated_at": _iso(w.updated_at),
            }
            for w in api_gateway_store.list_webhooks(user_id)
        ]
        api_key_usage_daily = [
            {
                "usage_date": _iso(u.usage_date),
                "key_id": str(u.key_id),
                "key_prefix": u.key_prefix,
                "endpoint": u.endpoint,
                "status_class": u.status_class,
                "request_count": u.request_count,
                "cache_hits": u.cache_hits,
                "last_request_at": _iso(u.last_request_at),
            }
            for u in api_gateway_store.list_usage(
                user_id, from_date=date(1970, 1, 1), to_date=date(2999, 12, 31)
            )
        ]

    usage_quota_daily: list[dict[str, Any]] = []
    if quota_guard is not None:
        usage_quota_daily = quota_guard.list_usage_for_user(user_id)

    user_audit_logs = [
        {
            "audit_id": a.audit_id,
            "actor_user_id": str(a.actor_user_id) if a.actor_user_id else None,
            "actor_role": a.actor_role,
            "action": a.action,
            "resource_type": a.resource_type,
            "resource_id": a.resource_id,
            "outcome": a.outcome,
            "metadata_json": dict(a.metadata_json),
            "created_at": _iso(a.created_at),
        }
        for a in app_store.list_user_audit_logs_all(user_id)
    ]

    hitl_feedback: list[dict[str, Any]] = []
    if hitl_store is not None:
        hitl_feedback = [
            {
                "feedback_id": str(f.feedback_id),
                "ticker": f.ticker,
                "icb_code_level2": f.icb_code_level2,
                "period_end_date": _iso(f.period_end_date),
                "signal_code": f.signal_code,
                "verdict": f.verdict,
                "reason_category": f.reason_category,
                "note": f.note,
                "citation_page": f.citation_page,
                "created_at": _iso(f.created_at),
            }
            for f in hitl_store.list_feedback_for_user(user_id)
        ]

    forensic_runs: list[dict[str, Any]] = []
    forensic_escalations: list[dict[str, Any]] = []
    if forensic_agent_store is not None:
        forensic_runs = [
            {
                "run_id": str(r.run_id),
                "ticker": r.ticker,
                "snapshot_id": r.snapshot_id,
                "as_of_date": _iso(r.as_of_date),
                "trigger_type": r.trigger_type,
                "trigger_event_id": str(r.trigger_event_id)
                if r.trigger_event_id
                else None,
                "execution_mode": r.execution_mode,
                "status": r.status,
                "verifier_status": r.verifier_status,
                "compliance_passed": r.compliance_passed,
                "created_at": _iso(r.created_at),
                "updated_at": _iso(r.updated_at),
                "completed_at": _iso(r.completed_at),
            }
            for r in forensic_agent_store.list_runs_for_pdpl_export(user_id)
        ]
        forensic_escalations = [
            {
                "escalation_id": str(e.escalation_id),
                "run_id": str(e.run_id),
                "ticker": e.ticker,
                "snapshot_id": e.snapshot_id,
                "category": e.category,
                "status": e.status,
                "summary_vi": e.summary_vi,
                "resolution_note": e.resolution_note,
                "created_at": _iso(e.created_at),
                "updated_at": _iso(e.updated_at),
            }
            for e in forensic_agent_store.list_escalations_for_pdpl_export(user_id)
        ]

    return {
        "exported_at": ts.isoformat(),
        "legal_basis": DEFAULT_DATA_DELETION_POLICY.legal_basis,
        "profile": {
            "user_id": str(db_user.user_id),
            "email": db_user.email,
            "display_name": db_user.display_name,
            "role": db_user.role.value,
            "created_at": _iso(db_user.created_at),
        },
        "consents": consents,
        "sessions": sessions,
        "watchlists": watchlists,
        "saved_screens": saved_screens,
        "analyst_notes": analyst_notes,
        "workspace_handoff_state": handoff_payload,
        "alert_subscriptions": alert_subscriptions,
        "alert_push_devices": alert_push_devices,
        "user_notifications": user_notifications,
        "private_dossiers": private_dossiers,
        "api_keys": api_keys,
        "b2b_webhook_endpoints": b2b_webhooks,
        "api_key_usage_daily": api_key_usage_daily,
        "usage_quota_daily": usage_quota_daily,
        "user_audit_logs": user_audit_logs,
        "hitl_flag_feedback": hitl_feedback,
        "forensic_investigation_runs": forensic_runs,
        "forensic_ops_escalations": forensic_escalations,
    }


def collect_pdpl_export_for_app_state(
    state: Any,
    *,
    user_id: UUID,
    app_store: AppStoreProtocol,
) -> dict[str, Any]:
    """Resolve all domain stores from ``app.state`` and build PDPL export JSON."""
    return build_pdpl_export_payload(
        user_id=user_id,
        app_store=app_store,
        alert_store=_resolve_store(
            state, resolver_attr="_resolve_alert_store", store_attr="_alert_store"
        ),
        private_credit_store=_resolve_store(
            state,
            resolver_attr="_resolve_private_credit_store",
            store_attr="_private_credit_store",
        ),
        api_gateway_store=_resolve_store(
            state,
            resolver_attr="_resolve_api_gateway_store",
            store_attr="_api_gateway_store",
        ),
        quota_guard=getattr(state, "_quota_guard", None),
        hitl_store=_resolve_store(
            state, resolver_attr="_resolve_hitl_store", store_attr="_hitl_store"
        ),
        forensic_agent_store=_resolve_store(
            state,
            resolver_attr="_resolve_forensic_agent_store",
            store_attr="_forensic_agent_store",
        ),
    )


def invoke_user_erased_callbacks(state: Any, user_id: UUID) -> None:
    """Run all registered domain-store erasure hooks on ``app.state``."""
    callbacks: tuple[Callable[[UUID], None], ...] | list[Callable[[UUID], None]] = (
        getattr(state, "_on_user_erased_callbacks", ()) or ()
    )
    for cb in callbacks:
        if callable(cb):
            cb(user_id)


__all__ = [
    "EXPORT_CONTENT_DISPOSITION",
    "EXPORT_FILENAME",
    "build_pdpl_export_payload",
    "collect_pdpl_export_for_app_state",
    "invoke_user_erased_callbacks",
]
