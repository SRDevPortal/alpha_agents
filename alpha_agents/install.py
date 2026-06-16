from __future__ import annotations

import json

import frappe
from frappe.utils.password import remove_encrypted_password


MANAGER_ROLE = "Alpha Agents Manager"
OPERATOR_ROLE = "Alpha Agents Operator"

MAIN_DOCTYPES = [
    "Alpha Agent",
    "Alpha Brain",
    "Alpha Channel Account",
    "Alpha ERP Connection",
    "Alpha Error Log",
    "Alpha Retry Policy",
    "Alpha Skill",
    "Alpha Task",
    "Alpha Task Attempt",
    "Alpha Webhook Event",
]


def after_install() -> None:
    after_migrate()


def after_migrate() -> None:
    ensure_roles()
    ensure_defaults()
    if frappe.conf.get("alpha_agents_seed_sample_data"):
        ensure_sample_data()
    else:
        sanitize_sample_data()
    ensure_workspace()


def ensure_roles() -> None:
    for role_name in (MANAGER_ROLE, OPERATOR_ROLE):
        if not frappe.db.exists("Role", role_name):
            role = frappe.new_doc("Role")
            role.role_name = role_name
            role.desk_access = 1
            role.insert(ignore_permissions=True)


def ensure_defaults() -> None:
    for skill in [
        {
            "skill_key": "livekit_calling",
            "skill_name": "LiveKit Calling",
            "skill_type": "Communication",
            "requires_channel_account": 1,
            "requires_erp_access": 1,
        },
        {
            "skill_key": "whatsapp_calling",
            "skill_name": "WhatsApp Calling",
            "skill_type": "Communication",
            "requires_channel_account": 1,
            "requires_erp_access": 1,
        },
        {
            "skill_key": "whatsapp_writing",
            "skill_name": "WhatsApp Writing",
            "skill_type": "Communication",
            "requires_channel_account": 1,
            "requires_erp_access": 1,
        },
        {
            "skill_key": "create_erp_issue",
            "skill_name": "Create ERP Issue",
            "skill_type": "Escalation",
            "requires_erp_access": 1,
            "input_schema_json": json.dumps(
                {
                    "task": "Alpha Task name",
                    "subject": "Issue subject",
                    "description": "Failure details for human review",
                },
                indent=2,
            ),
        },
        {
            "skill_key": "read_erp_doc",
            "skill_name": "Read ERP Document",
            "skill_type": "ERP Action",
            "requires_erp_access": 1,
        },
        {
            "skill_key": "update_erp_doc",
            "skill_name": "Update ERP Document",
            "skill_type": "ERP Action",
            "requires_erp_access": 1,
        },
    ]:
        _upsert("Alpha Skill", "skill_key", skill)

    _upsert(
        "Alpha Retry Policy",
        "policy_name",
        {
            "policy_name": "Standard Retry",
            "max_retries": 3,
            "backoff_type": "Exponential",
            "initial_delay_seconds": 60,
            "max_delay_seconds": 900,
            "retry_only_in_working_hours": 1,
            "escalate_after_retries_exhausted": 1,
            "escalation_skill": "create_erp_issue",
        },
    )


def _upsert(doctype: str, key_field: str, values: dict) -> None:
    name = frappe.db.exists(doctype, {key_field: values[key_field]})
    doc = frappe.get_doc(doctype, name) if name else frappe.new_doc(doctype)
    doc.update(values)
    if name:
        doc.save(ignore_permissions=True)
    else:
        doc.insert(ignore_permissions=True)
    return doc.name


def ensure_sample_data() -> None:
    _upsert(
        "Alpha Brain",
        "brain_key",
        {
            "enabled": 1,
            "brain_key": "sample-openai-writing",
            "brain_name": "Sample OpenAI Writing Brain",
            "provider": "OpenAI",
            "model": "gpt-4.1-mini",
            "temperature": 0.3,
            "max_tokens": 1200,
            "timeout_seconds": 60,
            "cost_priority": "Balanced",
            "supports_writing": 1,
            "config_json": json.dumps({"purpose": "Sample brain for WhatsApp replies and ERP issue summaries"}, indent=2),
        },
    )
    _upsert(
        "Alpha Brain",
        "brain_key",
        {
            "enabled": 1,
            "brain_key": "sample-gemini-calling",
            "brain_name": "Sample Gemini Calling Brain",
            "provider": "Gemini",
            "model": "gemini-1.5-flash",
            "temperature": 0.2,
            "max_tokens": 1000,
            "timeout_seconds": 60,
            "cost_priority": "Low Cost",
            "supports_calling": 1,
            "supports_writing": 1,
            "config_json": json.dumps({"purpose": "Sample brain for voice/calling workflows"}, indent=2),
        },
    )

    for skill_key, default_brain, fallback_brain in [
        ("whatsapp_writing", "sample-openai-writing", "sample-gemini-calling"),
        ("whatsapp_calling", "sample-gemini-calling", "sample-openai-writing"),
        ("livekit_calling", "sample-gemini-calling", "sample-openai-writing"),
        ("create_erp_issue", "sample-openai-writing", "sample-gemini-calling"),
    ]:
        skill_name = frappe.db.exists("Alpha Skill", {"skill_key": skill_key})
        if skill_name:
            skill = frappe.get_doc("Alpha Skill", skill_name)
            skill.default_brain = default_brain
            skill.fallback_brain = fallback_brain
            skill.save(ignore_permissions=True)

    erp_name = _upsert(
        "Alpha ERP Connection",
        "connection_name",
        {
            "enabled": 1,
            "connection_name": "Sample ERP Connection",
            "erp_url": "https://erp.example.com",
            "access_token": "sample-agent-runtime-token",
            "webhook_token": "sample-webhook-token",
            "auth_type": "Bearer",
            "default_company": "Sample Company",
            "allowed_doctypes": "Lead,Issue,Customer",
            "test_status": "Untested",
        },
    )
    whatsapp_name = _upsert(
        "Alpha Channel Account",
        "account_key",
        {
            "enabled": 1,
            "account_key": "sample-whatsapp",
            "account_name": "Sample WhatsApp Bridge",
            "channel_type": "WhatsApp",
            "provider_type": "Sample Bridge",
            "base_url": "https://whatsapp.example.com",
            "default_from": "+919999999999",
            "config_json": json.dumps({"send_path": "/api/send", "status_path": "/api/status"}, indent=2),
        },
    )
    livekit_name = _upsert(
        "Alpha Channel Account",
        "account_key",
        {
            "enabled": 1,
            "account_key": "sample-livekit",
            "account_name": "Sample LiveKit Account",
            "channel_type": "LiveKit",
            "provider_type": "LiveKit",
            "base_url": "https://livekit.example.com",
            "config_json": json.dumps({"room_prefix": "alpha-agent-sample"}, indent=2),
        },
    )
    retry_name = _upsert(
        "Alpha Retry Policy",
        "policy_name",
        {
            "enabled": 1,
            "policy_name": "Sample Escalating Retry",
            "max_retries": 2,
            "backoff_type": "Exponential",
            "initial_delay_seconds": 60,
            "max_delay_seconds": 600,
            "retry_only_in_working_hours": 1,
            "escalate_after_retries_exhausted": 1,
            "escalation_skill": "create_erp_issue",
            "notify_email": "support@example.com",
        },
    )

    agent_name = _ensure_sample_agent(erp_name, whatsapp_name, livekit_name)
    error_agent_name = _ensure_sample_error_agent(erp_name)
    _link_sample_escalation(agent_name, error_agent_name, retry_name)
    task_name, event_name = _ensure_sample_task(agent_name, erp_name, retry_name)
    _ensure_sample_attempt(task_name, agent_name)
    _ensure_sample_error(task_name, agent_name, event_name)


def sanitize_sample_data() -> None:
    for doctype, filters, password_fields in [
        ("Alpha ERP Connection", {"connection_name": "Sample ERP Connection"}, ["access_token", "webhook_token", "api_key", "api_secret"]),
        ("Alpha Channel Account", {"account_key": ["in", ["sample-whatsapp", "sample-livekit"]]}, ["api_key", "api_secret", "webhook_secret"]),
        ("Alpha Agent", {"agent_key": ["in", ["sample-support-agent", "sample-error-agent"]]}, []),
        ("Alpha Brain", {"brain_key": ["in", ["sample-openai-writing", "sample-gemini-calling"]]}, ["api_key"]),
    ]:
        for name in frappe.get_all(doctype, filters=filters, pluck="name"):
            frappe.db.set_value(doctype, name, "enabled", 0, update_modified=False)
            for fieldname in password_fields:
                remove_encrypted_password(doctype, name, fieldname)


def _ensure_sample_agent(erp_name: str, whatsapp_name: str, livekit_name: str) -> str:
    agent_name = frappe.db.exists("Alpha Agent", {"agent_key": "sample-support-agent"})
    agent = frappe.get_doc("Alpha Agent", agent_name) if agent_name else frappe.new_doc("Alpha Agent")
    agent.update(
        {
            "enabled": 1,
            "agent_key": "sample-support-agent",
            "agent_name": "Sample Support Agent",
            "agent_email": "sample.support.agent@example.com",
            "description": "Sample agent that handles ERP lead follow-up and support messages.",
            "personality": "Polite, concise, and action-oriented.",
            "system_prompt": "Help users by reading ERP context, writing clear WhatsApp replies, and escalating failures as ERP issues.",
            "erp_connection": erp_name,
            "default_brain": "sample-openai-writing",
            "fallback_brain": "sample-gemini-calling",
            "auto_escalate_failures": 1,
        }
    )
    agent.skills = []
    for skill, channel, brain, priority in [
        ("whatsapp_writing", whatsapp_name, "sample-openai-writing", 10),
        ("whatsapp_calling", whatsapp_name, "sample-gemini-calling", 20),
        ("livekit_calling", livekit_name, "sample-gemini-calling", 30),
    ]:
        agent.append(
            "skills",
            {
                "enabled": 1,
                "skill": skill,
                "channel_account": channel,
                "brain_override": brain,
                "priority": priority,
                "skill_config_json": json.dumps({"sample": True}, indent=2),
            },
        )
    _add_sample_schedule_and_limits(agent)
    if agent_name:
        agent.save(ignore_permissions=True)
    else:
        agent.insert(ignore_permissions=True)
    return agent.name


def _ensure_sample_error_agent(erp_name: str) -> str:
    agent_name = frappe.db.exists("Alpha Agent", {"agent_key": "sample-error-agent"})
    agent = frappe.get_doc("Alpha Agent", agent_name) if agent_name else frappe.new_doc("Alpha Agent")
    agent.update(
        {
            "enabled": 1,
            "agent_key": "sample-error-agent",
            "agent_name": "Sample Error Reporting Agent",
            "agent_email": "sample.error.agent@example.com",
            "description": "Sample escalation agent that creates ERP Issues for failures needing human attention.",
            "personality": "Precise, factual, and helpful to support teams.",
            "system_prompt": "Convert execution failures into clear ERP Issue records with context and suggested next action.",
            "erp_connection": erp_name,
            "default_brain": "sample-openai-writing",
            "fallback_brain": "sample-gemini-calling",
        }
    )
    agent.skills = []
    agent.append(
        "skills",
        {
            "enabled": 1,
            "skill": "create_erp_issue",
            "brain_override": "sample-openai-writing",
            "priority": 10,
            "skill_config_json": json.dumps({"issue_priority": "Medium"}, indent=2),
        },
    )
    _add_sample_schedule_and_limits(agent)
    if agent_name:
        agent.save(ignore_permissions=True)
    else:
        agent.insert(ignore_permissions=True)
    return agent.name


def _add_sample_schedule_and_limits(agent) -> None:
    agent.schedule = []
    for day in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]:
        agent.append("schedule", {"enabled": 1, "day": day, "start_time": "09:00:00", "end_time": "18:00:00", "timezone": "Asia/Kolkata"})
    agent.limits = []
    for limit_type, value, period, skill in [
        ("Max Concurrent Tasks", 3, "Per Day", None),
        ("Max WhatsApp Messages Per Day", 100, "Per Day", "whatsapp_writing"),
        ("Max Calls Per Day", 25, "Per Day", "livekit_calling"),
    ]:
        agent.append("limits", {"enabled": 1, "limit_type": limit_type, "value": value, "period": period, "applies_to_skill": skill})


def _link_sample_escalation(agent_name: str, error_agent_name: str, retry_name: str) -> None:
    agent = frappe.get_doc("Alpha Agent", agent_name)
    agent.escalation_agent = error_agent_name
    agent.save(ignore_permissions=True)
    retry = frappe.get_doc("Alpha Retry Policy", retry_name)
    retry.escalation_agent = error_agent_name
    retry.save(ignore_permissions=True)


def _ensure_sample_task(agent_name: str, erp_name: str, retry_name: str) -> tuple[str, str]:
    event_name = frappe.db.exists("Alpha Webhook Event", {"source_system": "sample-erp", "erp_document_name": "LEAD-SAMPLE-0001"})
    event = frappe.get_doc("Alpha Webhook Event", event_name) if event_name else frappe.new_doc("Alpha Webhook Event")
    payload = {
        "source_system": "sample-erp",
        "event_type": "Lead Created",
        "doctype": "Lead",
        "docname": "LEAD-SAMPLE-0001",
        "agent": agent_name,
        "skill": "whatsapp_writing",
        "payload": {
            "customer_name": "Asha Sample",
            "mobile_no": "+919888888888",
            "message": "New lead needs a polite follow-up.",
        },
    }
    event.update(
        {
            "status": "Processed",
            "source_system": "sample-erp",
            "event_type": "Lead Created",
            "idempotency_key": "sample-erp:LEAD-SAMPLE-0001:Lead Created",
            "erp_connection": erp_name,
            "erp_doctype": "Lead",
            "erp_document_name": "LEAD-SAMPLE-0001",
            "received_at": frappe.utils.now(),
            "processed_at": frappe.utils.now(),
            "payload_json": json.dumps(payload, indent=2),
        }
    )
    if event_name:
        event.save(ignore_permissions=True)
    else:
        event.insert(ignore_permissions=True)

    task_name = frappe.db.exists("Alpha Task", {"webhook_event": event.name, "erp_document_name": "LEAD-SAMPLE-0001"})
    task = frappe.get_doc("Alpha Task", task_name) if task_name else frappe.new_doc("Alpha Task")
    agent = frappe.get_doc("Alpha Agent", agent_name)
    task.update(
        {
            "status": "Completed",
            "source_erp": erp_name,
            "webhook_event": event.name,
            "erp_doctype": "Lead",
            "erp_document_name": "LEAD-SAMPLE-0001",
            "target_agent": agent_name,
            "assigned_agent": agent_name,
            "required_skill": "whatsapp_writing",
            "brain_used": "sample-openai-writing",
            "fallback_brain_used": "sample-gemini-calling",
            "agent_queue": agent.agent_queue,
            "retry_policy": retry_name,
            "attempt_count": 1,
            "context_json": json.dumps(payload["payload"], indent=2),
            "result_json": json.dumps({"status": "completed", "draft_reply": "Hi Asha, thanks for your interest. Our team will reach out shortly."}, indent=2),
        }
    )
    if task_name:
        task.save(ignore_permissions=True)
    else:
        task.insert(ignore_permissions=True)
    event.created_task = task.name
    event.save(ignore_permissions=True)
    return task.name, event.name


def _ensure_sample_attempt(task_name: str, agent_name: str) -> None:
    attempt_name = frappe.db.exists("Alpha Task Attempt", {"task": task_name, "status": "Succeeded"})
    attempt = frappe.get_doc("Alpha Task Attempt", attempt_name) if attempt_name else frappe.new_doc("Alpha Task Attempt")
    attempt.update(
        {
            "status": "Succeeded",
            "task": task_name,
            "agent": agent_name,
            "skill": "whatsapp_writing",
            "brain": "sample-openai-writing",
            "started_at": frappe.utils.now(),
            "ended_at": frappe.utils.now(),
            "request_json": json.dumps({"customer_name": "Asha Sample", "message": "New lead needs a polite follow-up."}, indent=2),
            "response_json": json.dumps({"draft_reply": "Hi Asha, thanks for your interest. Our team will reach out shortly."}, indent=2),
        }
    )
    if attempt_name:
        attempt.save(ignore_permissions=True)
    else:
        attempt.insert(ignore_permissions=True)


def _ensure_sample_error(task_name: str, agent_name: str, event_name: str) -> None:
    error_name = frappe.db.exists("Alpha Error Log", {"task": task_name, "error_type": "Sample Human Review"})
    error = frappe.get_doc("Alpha Error Log", error_name) if error_name else frappe.new_doc("Alpha Error Log")
    error.update(
        {
            "status": "Open",
            "error_type": "Sample Human Review",
            "message": "Sample: ERP issue creation would happen here after retries are exhausted.",
            "agent": agent_name,
            "task": task_name,
            "webhook_event": event_name,
            "source": "sample-data",
            "requires_human_intervention": 1,
            "erp_issue": "ISS-SAMPLE-0001",
            "details_json": json.dumps({"why": "Demonstrates failure escalation data"}, indent=2),
        }
    )
    if error_name:
        error.save(ignore_permissions=True)
    else:
        error.insert(ignore_permissions=True)


def ensure_workspace() -> None:
    content = [
        _shortcut("Alpha Agent", 3),
        _shortcut("Alpha Task", 3),
        _shortcut("Alpha Webhook Event", 3),
        _shortcut("Alpha Error Log", 3),
        _spacer(),
        _shortcut("Alpha Skill", 3),
        _shortcut("Alpha Brain", 3),
        _shortcut("Alpha ERP Connection", 3),
        _shortcut("Alpha Retry Policy", 3),
        _shortcut("Alpha Channel Account", 3),
        _shortcut("Alpha Task Attempt", 3),
    ]
    shortcut_names = [
        "Alpha Agent",
        "Alpha Task",
        "Alpha Webhook Event",
        "Alpha Error Log",
        "Alpha Skill",
        "Alpha Brain",
        "Alpha ERP Connection",
        "Alpha Retry Policy",
        "Alpha Channel Account",
        "Alpha Task Attempt",
    ]

    workspace = frappe.get_doc("Workspace", "Alpha Agents") if frappe.db.exists("Workspace", "Alpha Agents") else frappe.new_doc("Workspace")
    workspace.update(
        {
            "doctype": "Workspace",
            "name": "Alpha Agents",
            "label": "Alpha Agents",
            "title": "Alpha Agents",
            "module": "Alpha Agents",
            "public": 1,
            "is_hidden": 0,
            "content": json.dumps(content),
        }
    )
    workspace.shortcuts = []
    for idx, doctype in enumerate(shortcut_names, start=1):
        workspace.append(
            "shortcuts",
            {
                "type": "DocType",
                "label": doctype,
                "link_to": doctype,
                "doc_view": "List",
                "idx": idx,
            },
        )
    if workspace.get("__islocal"):
        workspace.insert(ignore_permissions=True)
    else:
        workspace.save(ignore_permissions=True)


def _shortcut(name: str, col: int) -> dict:
    return {"id": frappe.generate_hash(length=10), "type": "shortcut", "data": {"shortcut_name": name, "col": col}}


def _spacer() -> dict:
    return {"id": frappe.generate_hash(length=10), "type": "spacer", "data": {"col": 12}}
