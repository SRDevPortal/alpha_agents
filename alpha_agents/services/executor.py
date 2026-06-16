from __future__ import annotations

import json
from urllib.parse import quote

import frappe
from frappe.utils import add_to_date, now

from alpha_agents.services import erp
from alpha_agents.tasks import (
    enqueue_task_if_working,
    is_agent_at_capacity,
    is_agent_daily_task_limit_reached,
    is_agent_working,
)


def execute_task(task_name: str) -> dict:
    if not frappe.db.exists("Alpha Task", task_name):
        return {"missing": task_name}

    task = frappe.get_doc("Alpha Task", task_name)
    if task.status in {"Completed", "Cancelled", "Escalated"}:
        return {"skipped": task.status}

    deferred = _defer_if_agent_unavailable(task)
    if deferred:
        return deferred

    task.status = "Running"
    task.attempt_count = int(task.attempt_count or 0) + 1
    task.save(ignore_permissions=True)

    attempt = frappe.new_doc("Alpha Task Attempt")
    attempt.update(
        {
            "status": "Started",
            "task": task.name,
            "agent": task.assigned_agent,
            "skill": task.required_skill,
            "brain": task.brain_used,
            "started_at": now(),
            "request_json": task.context_json,
        }
    )
    attempt.insert(ignore_permissions=True)

    try:
        context = json.loads(task.context_json or "{}")
        result = _run_task(task, context)
        task.status = "Completed"
        task.result_json = json.dumps(result, indent=2, sort_keys=True)
        task.last_error = ""
        task.save(ignore_permissions=True)

        attempt.status = "Succeeded"
        attempt.response_json = task.result_json
        attempt.ended_at = now()
        attempt.save(ignore_permissions=True)
        return result
    except Exception as exc:
        _handle_failure(task, attempt, exc)
        raise


def _defer_if_agent_unavailable(task) -> dict | None:
    if not task.assigned_agent or not frappe.db.exists("Alpha Agent", task.assigned_agent):
        return None

    agent = frappe.get_doc("Alpha Agent", task.assigned_agent)
    if not agent.enabled:
        task.status = "Waiting For Working Hours"
        task.last_error = "Assigned agent is disabled"
        task.save(ignore_permissions=True)
        return {"deferred": task.status, "reason": task.last_error}

    if not is_agent_working(agent):
        task.status = "Waiting For Working Hours"
        task.last_error = "Agent is outside working hours"
        task.save(ignore_permissions=True)
        return {"deferred": task.status, "reason": task.last_error}

    if is_agent_at_capacity(agent.name):
        task.status = "Waiting For Capacity"
        task.last_error = "Agent concurrency limit reached"
        task.save(ignore_permissions=True)
        return {"deferred": task.status, "reason": task.last_error}

    if is_agent_daily_task_limit_reached(agent.name, task.name):
        task.status = "Waiting For Capacity"
        task.last_error = "Agent daily task limit reached"
        task.save(ignore_permissions=True)
        return {"deferred": task.status, "reason": task.last_error}

    return None


def _run_task(task, context: dict) -> dict:
    agent, skill = _get_execution_context(task)

    if skill.skill_key == "create_erp_issue":
        return erp.create_issue(
            agent.erp_connection,
            context.get("subject") or f"Alpha Agent Failure: {task.name}",
            context.get("description") or json.dumps(context, indent=2, sort_keys=True),
        )

    if skill.skill_key == "read_erp_doc":
        doctype = context.get("doctype") or task.erp_doctype
        docname = context.get("docname") or task.erp_document_name
        if not doctype or not docname:
            frappe.throw("doctype and docname are required to read ERP document")
        return erp.request(agent.erp_connection, "GET", f"/api/resource/{quote(doctype)}/{quote(docname)}")

    if skill.skill_key == "update_erp_doc":
        doctype = context.get("doctype") or task.erp_doctype
        docname = context.get("docname") or task.erp_document_name
        data = context.get("data") or context.get("fields")
        if not doctype or not docname or not isinstance(data, dict):
            frappe.throw("doctype, docname, and data are required to update ERP document")
        return erp.request(agent.erp_connection, "PUT", f"/api/resource/{quote(doctype)}/{quote(docname)}", json=data)

    frappe.throw(f"Skill execution is not implemented: {skill.skill_name or skill.name}")


def _get_execution_context(task):
    if not task.assigned_agent or not frappe.db.exists("Alpha Agent", task.assigned_agent):
        frappe.throw("Valid assigned agent is required")

    agent = frappe.get_doc("Alpha Agent", task.assigned_agent)
    if not agent.enabled:
        frappe.throw("Assigned agent is disabled")

    if not task.required_skill or not frappe.db.exists("Alpha Skill", task.required_skill):
        frappe.throw("Valid required skill is required")

    skill = frappe.get_doc("Alpha Skill", task.required_skill)
    if skill.requires_erp_access and not agent.erp_connection:
        frappe.throw("Agent ERP Connection is required for this skill")

    return agent, skill


def _handle_failure(task, attempt, exc: Exception) -> None:
    message = str(exc)
    attempt.status = "Failed"
    attempt.error_message = message
    attempt.ended_at = now()
    attempt.save(ignore_permissions=True)

    task.last_error = message
    if _can_retry(task, exc):
        task.status = "Retry Scheduled"
        task.retry_count = int(task.retry_count or 0) + 1
        task.next_retry_at = _next_retry_at(task)
    else:
        task.status = "Failed"
    task.save(ignore_permissions=True)

    error = frappe.new_doc("Alpha Error Log")
    error.update(
        {
            "status": "Open",
            "error_type": "Task Execution",
            "message": message,
            "agent": task.assigned_agent,
            "task": task.name,
            "webhook_event": task.webhook_event,
            "source": "executor",
            "requires_human_intervention": 1 if task.status == "Failed" else 0,
        }
    )
    error.insert(ignore_permissions=True)
    if task.status == "Failed":
        _create_escalation_task(task, message)


def _can_retry(task, exc: Exception) -> bool:
    if not task.retry_policy:
        return False
    policy = frappe.get_doc("Alpha Retry Policy", task.retry_policy)
    if not policy.enabled or int(task.retry_count or 0) >= int(policy.max_retries or 0):
        return False

    error_type = exc.__class__.__name__
    error_message = str(exc)
    blocked = _csv(policy.do_not_retry_error_types)
    allowed = _csv(policy.retry_on_error_types)
    if any(item in error_type or item in error_message for item in blocked):
        return False
    if allowed and not any(item in error_type or item in error_message for item in allowed):
        return False

    if policy.retry_only_in_working_hours and task.assigned_agent and frappe.db.exists("Alpha Agent", task.assigned_agent):
        agent = frappe.get_doc("Alpha Agent", task.assigned_agent)
        if not is_agent_working(agent):
            return True
    return True


def _next_retry_at(task) -> str:
    policy = frappe.get_doc("Alpha Retry Policy", task.retry_policy)
    retry_count = int(task.retry_count or 0)
    initial = int(policy.initial_delay_seconds or 60)
    max_delay = int(policy.max_delay_seconds or initial)
    if policy.backoff_type == "Fixed":
        delay = initial
    elif policy.backoff_type == "Linear":
        delay = initial * max(1, retry_count)
    else:
        delay = initial * (2 ** max(0, retry_count - 1))
    return add_to_date(now(), seconds=min(delay, max_delay), as_string=True)


def _csv(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def _create_escalation_task(task, message: str) -> None:
    if not task.retry_policy or task.required_skill == "create_erp_issue":
        return

    policy = frappe.get_doc("Alpha Retry Policy", task.retry_policy)
    if not policy.escalate_after_retries_exhausted or not policy.escalation_agent or not policy.escalation_skill:
        return
    if not frappe.db.exists("Alpha Agent", policy.escalation_agent):
        return

    agent = frappe.get_doc("Alpha Agent", policy.escalation_agent)
    if not agent.enabled:
        return

    escalation = frappe.new_doc("Alpha Task")
    escalation.update(
        {
            "status": "Queued",
            "source_erp": task.source_erp,
            "webhook_event": task.webhook_event,
            "erp_doctype": task.erp_doctype,
            "erp_document_name": task.erp_document_name,
            "target_agent": agent.name,
            "assigned_agent": agent.name,
            "required_skill": policy.escalation_skill,
            "brain_used": agent.default_brain,
            "fallback_brain_used": agent.fallback_brain,
            "agent_queue": agent.agent_queue,
            "context_json": json.dumps(
                {
                    "subject": f"Alpha Agent Failure: {task.name}",
                    "description": f"Task {task.name} failed and needs human review.\n\nError:\n{message}",
                    "failed_task": task.name,
                    "failed_agent": task.assigned_agent,
                },
                indent=2,
                sort_keys=True,
            ),
        }
    )
    escalation.insert(ignore_permissions=True)
    enqueue_task_if_working(escalation.name)
