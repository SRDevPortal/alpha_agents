from __future__ import annotations

import json

import frappe


@frappe.whitelist()
def toggle_agents(agents: str | list[str], enabled: int | str) -> dict:
    if not (frappe.has_role("System Manager") or frappe.has_role("Alpha Agents Manager")):
        frappe.throw("Not permitted to toggle agents", frappe.PermissionError)

    if isinstance(agents, str):
        agents = json.loads(agents)

    enabled = 1 if str(enabled) in {"1", "true", "True"} else 0
    for agent in agents:
        if not frappe.has_permission("Alpha Agent", "write", agent):
            frappe.throw(f"Not permitted to update agent: {agent}", frappe.PermissionError)
        frappe.db.set_value("Alpha Agent", agent, "enabled", enabled)

    return {"updated": len(agents), "enabled": enabled}
