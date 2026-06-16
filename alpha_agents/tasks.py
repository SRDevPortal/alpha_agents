from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo
from zoneinfo import ZoneInfoNotFoundError

import frappe
from frappe.utils import now, today

EXECUTION_QUEUE = "default"


def process_retry_queue() -> dict:
    task_names = frappe.get_all(
        "Alpha Task",
        filters={"status": ["in", ["Waiting For Working Hours", "Waiting For Capacity"]]},
        pluck="name",
        limit=100,
    )
    retry_task_names = frappe.get_all(
        "Alpha Task",
        filters={"status": "Retry Scheduled", "next_retry_at": ["<=", now()]},
        pluck="name",
        limit=100,
    )
    task_names = list(dict.fromkeys([*task_names, *retry_task_names]))

    queued = 0
    for task_name in task_names:
        if enqueue_task_if_working(task_name):
            queued += 1
    return {"queued": queued}


def enqueue_task_if_working(task_name: str) -> bool:
    task = frappe.get_doc("Alpha Task", task_name)
    if not task.assigned_agent or not frappe.db.exists("Alpha Agent", task.assigned_agent):
        task.status = "Failed"
        task.last_error = "Valid assigned agent is required"
        task.save(ignore_permissions=True)
        return False

    agent = frappe.get_doc("Alpha Agent", task.assigned_agent)
    if not agent.enabled:
        task.status = "Waiting For Working Hours"
        task.last_error = "Assigned agent is disabled"
        task.save(ignore_permissions=True)
        return False

    if not is_agent_working(agent):
        task.status = "Waiting For Working Hours"
        task.last_error = "Agent is outside working hours"
        task.save(ignore_permissions=True)
        return False

    if is_agent_queue_at_capacity(agent.name, task.name):
        task.status = "Waiting For Capacity"
        task.last_error = "Agent concurrency limit reached"
        task.save(ignore_permissions=True)
        return False

    if is_agent_daily_task_limit_reached(agent.name, task.name):
        task.status = "Waiting For Capacity"
        task.last_error = "Agent daily task limit reached"
        task.save(ignore_permissions=True)
        return False

    task.status = "Queued"
    task.last_error = ""
    task.save(ignore_permissions=True)
    frappe.enqueue(
        "alpha_agents.services.executor.execute_task",
        queue=EXECUTION_QUEUE,
        task_name=task.name,
        enqueue_after_commit=True,
    )
    return True


def is_agent_at_capacity(agent_name: str) -> bool:
    return running_task_count(agent_name) >= max_concurrent_tasks(agent_name)


def is_agent_queue_at_capacity(agent_name: str, current_task_name: str | None = None) -> bool:
    return active_task_count(agent_name, current_task_name) >= max_concurrent_tasks(agent_name)


def active_task_count(agent_name: str, current_task_name: str | None = None) -> int:
    if not agent_name:
        return 0

    filters = {
        "assigned_agent": agent_name,
        "status": ["in", ["Queued", "Running"]],
    }
    if current_task_name:
        filters["name"] = ["!=", current_task_name]
    return frappe.db.count("Alpha Task", filters)


def running_task_count(agent_name: str) -> int:
    if not agent_name:
        return 0
    return frappe.db.count("Alpha Task", {"assigned_agent": agent_name, "status": "Running"})


def max_concurrent_tasks(agent_name: str) -> int:
    if not agent_name or not frappe.db.exists("Alpha Agent", agent_name):
        return 1

    agent = frappe.get_doc("Alpha Agent", agent_name)
    values = [
        int(row.value)
        for row in agent.limits
        if row.enabled and row.limit_type == "Max Concurrent Tasks" and int(row.value or 0) > 0
    ]
    if values:
        return min(values)
    return int(frappe.conf.get("alpha_agents_default_max_concurrent_tasks") or 1)


def is_agent_daily_task_limit_reached(agent_name: str, current_task_name: str | None = None) -> bool:
    limit = max_tasks_per_day(agent_name)
    if not limit:
        return False

    filters = {
        "assigned_agent": agent_name,
        "creation": [">=", f"{today()} 00:00:00"],
        "status": ["!=", "Cancelled"],
    }
    if current_task_name:
        filters["name"] = ["!=", current_task_name]
    return frappe.db.count("Alpha Task", filters) >= limit


def max_tasks_per_day(agent_name: str) -> int | None:
    if not agent_name or not frappe.db.exists("Alpha Agent", agent_name):
        return None

    agent = frappe.get_doc("Alpha Agent", agent_name)
    values = [
        int(row.value)
        for row in agent.limits
        if row.enabled and row.limit_type == "Max Tasks Per Day" and int(row.value or 0) > 0
    ]
    if values:
        return min(values)
    configured = int(frappe.conf.get("alpha_agents_default_max_tasks_per_agent_per_day") or 0)
    return configured or None


def is_agent_working(agent) -> bool:
    schedules = [row for row in agent.schedule if row.enabled]
    if not schedules:
        return False

    tz_name = next((row.timezone for row in schedules if row.timezone), "UTC")
    try:
        current = datetime.now(ZoneInfo(tz_name))
    except ZoneInfoNotFoundError:
        return False
    current_day = current.strftime("%A")
    current_time = current.time()

    for row in schedules:
        if row.day != current_day:
            continue
        start = _as_time(row.start_time)
        end = _as_time(row.end_time)
        if start <= end and start <= current_time <= end:
            return True
        if start > end and (current_time >= start or current_time <= end):
            return True
    return False


def _as_time(value) -> time:
    if isinstance(value, time):
        return value
    if hasattr(value, "seconds"):
        seconds = int(value.total_seconds())
        return time(seconds // 3600, (seconds % 3600) // 60, seconds % 60)
    return datetime.strptime(str(value), "%H:%M:%S").time()
