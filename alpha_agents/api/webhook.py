from __future__ import annotations

import hashlib
import hmac
import json
import time

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import now

from alpha_agents.tasks import enqueue_task_if_working


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=lambda: int(frappe.conf.get("alpha_agents_webhook_ip_rate_limit_per_minute") or 120), seconds=60, methods="POST")
def receive() -> dict:
    _enforce_payload_size()
    payload = _request_json()
    erp_connection = payload.get("erp_connection") or payload.get("source_erp")
    if not erp_connection:
        frappe.throw("ERP connection is required", frappe.PermissionError)

    _enforce_erp_rate_limit(erp_connection)
    _validate_connection_token(erp_connection)
    idempotency_key = _idempotency_key(payload, erp_connection)
    existing = frappe.db.exists("Alpha Webhook Event", {"idempotency_key": idempotency_key})
    if existing:
        event = frappe.get_doc("Alpha Webhook Event", existing)
        return {"status": "exists", "event": event.name, "task": event.created_task}

    event = frappe.new_doc("Alpha Webhook Event")
    event.update(
        {
            "status": "Received",
            "source_system": payload.get("source_system") or payload.get("source") or erp_connection,
            "event_type": payload.get("event_type"),
            "idempotency_key": idempotency_key,
            "erp_connection": erp_connection,
            "erp_doctype": payload.get("doctype") or payload.get("erp_doctype"),
            "erp_document_name": payload.get("docname") or payload.get("erp_document_name"),
            "received_at": now(),
            "payload_json": json.dumps(payload, indent=2, sort_keys=True),
        }
    )
    try:
        event.insert(ignore_permissions=True)
    except frappe.DuplicateEntryError:
        existing = frappe.db.exists("Alpha Webhook Event", {"idempotency_key": idempotency_key})
        if existing:
            event = frappe.get_doc("Alpha Webhook Event", existing)
            return {"status": "exists", "event": event.name, "task": event.created_task}
        raise

    try:
        task = _create_task_from_event(event, payload)
        event.status = "Processed"
        event.processed_at = now()
        event.created_task = task.name
        event.save(ignore_permissions=True)
        return {"status": "queued", "event": event.name, "task": task.name}
    except Exception as exc:
        event.status = "Failed"
        event.last_error = str(exc)
        event.save(ignore_permissions=True)
        raise


def _enforce_payload_size() -> None:
    request = getattr(frappe.local, "request", None)
    if not request:
        return

    max_bytes = int(frappe.conf.get("alpha_agents_webhook_max_payload_kb") or 256) * 1024
    content_length = request.content_length
    if content_length and content_length > max_bytes:
        frappe.local.response["http_status_code"] = 413
        frappe.throw(f"Webhook payload too large. Maximum size is {max_bytes // 1024} KB")


def _enforce_erp_rate_limit(erp_connection: str) -> None:
    limit = int(frappe.conf.get("alpha_agents_webhook_erp_rate_limit_per_minute") or 300)
    _enforce_cache_rate_limit(f"webhook-erp:{erp_connection}", limit, 60)


def _enforce_cache_rate_limit(key: str, limit: int, seconds: int) -> None:
    if limit <= 0:
        return

    window = int(time.time()) // seconds
    cache_key = frappe.cache.make_key(f"alpha-agents-rate-limit:{key}:{window}")
    if frappe.cache.get(cache_key) is None:
        frappe.cache.setex(cache_key, seconds, 0)

    count = frappe.cache.incrby(cache_key, 1)
    if count > limit:
        frappe.throw("Alpha Agents webhook rate limit exceeded", frappe.RateLimitExceededError)


def _request_json() -> dict:
    data = frappe.request.get_json(silent=True) if getattr(frappe.local, "request", None) else None
    if isinstance(data, dict):
        return data
    return dict(frappe.form_dict or {})


def _validate_connection_token(erp_connection: str) -> None:
    if not frappe.db.exists("Alpha ERP Connection", erp_connection):
        frappe.throw("Invalid ERP connection", frappe.PermissionError)

    connection = frappe.get_doc("Alpha ERP Connection", erp_connection)
    if not connection.enabled:
        frappe.throw("ERP connection is disabled", frappe.PermissionError)

    expected = connection.get_password("webhook_token") or ""
    if not expected:
        frappe.throw("Webhook token is required for this ERP connection", frappe.PermissionError)

    headers = frappe.local.request.headers
    token = headers.get("Authorization", "").removeprefix("Bearer ").strip() or headers.get("X-Alpha-Agents-Token")
    if not hmac.compare_digest(token or "", expected):
        frappe.throw("Invalid Alpha Agents webhook token", frappe.PermissionError)


def _idempotency_key(payload: dict, erp_connection: str) -> str:
    explicit = payload.get("idempotency_key") or payload.get("event_id")
    if explicit:
        return f"{erp_connection}:{explicit}"

    source = {
        "erp_connection": erp_connection,
        "source_system": payload.get("source_system") or payload.get("source"),
        "event_type": payload.get("event_type"),
        "doctype": payload.get("doctype") or payload.get("erp_doctype"),
        "docname": payload.get("docname") or payload.get("erp_document_name"),
    }
    return hashlib.sha256(json.dumps(source, sort_keys=True).encode("utf-8")).hexdigest()


def _create_task_from_event(event, payload: dict):
    agent = payload.get("agent") or payload.get("target_agent")
    skill = payload.get("skill") or payload.get("required_skill")
    if not agent or not frappe.db.exists("Alpha Agent", agent):
        frappe.throw("Valid agent is required")
    if not skill or not frappe.db.exists("Alpha Skill", skill):
        frappe.throw("Valid skill is required")

    agent_doc = frappe.get_doc("Alpha Agent", agent)
    if not agent_doc.enabled:
        frappe.throw("Target agent is disabled")
    if not _agent_has_skill(agent_doc, skill):
        frappe.throw("Target agent does not have the required skill")

    brain, fallback = _select_brain(agent_doc, skill)
    task = frappe.new_doc("Alpha Task")
    task.update(
        {
            "status": "Queued",
            "source_erp": event.erp_connection,
            "webhook_event": event.name,
            "erp_doctype": event.erp_doctype,
            "erp_document_name": event.erp_document_name,
            "target_agent": agent_doc.name,
            "assigned_agent": agent_doc.name,
            "required_skill": skill,
            "brain_used": brain,
            "fallback_brain_used": fallback,
            "agent_queue": agent_doc.agent_queue,
            "retry_policy": payload.get("retry_policy") or _default_retry_policy(),
            "context_json": json.dumps(payload.get("payload") or payload, indent=2, sort_keys=True),
        }
    )
    task.insert(ignore_permissions=True)
    enqueue_task_if_working(task.name)
    return task


def _agent_has_skill(agent_doc, skill: str) -> bool:
    return any(row.enabled and row.skill == skill for row in agent_doc.skills)


def _select_brain(agent_doc, skill: str) -> tuple[str | None, str | None]:
    for row in agent_doc.skills:
        if row.enabled and row.skill == skill and row.brain_override:
            return row.brain_override, None

    skill_doc = frappe.get_doc("Alpha Skill", skill)
    return skill_doc.default_brain or agent_doc.default_brain, skill_doc.fallback_brain or agent_doc.fallback_brain


def _default_retry_policy() -> str | None:
    return frappe.db.exists("Alpha Retry Policy", {"policy_name": "Standard Retry"})
