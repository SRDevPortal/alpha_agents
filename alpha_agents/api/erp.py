from __future__ import annotations

import frappe

from alpha_agents.services.erp import test_connection


@frappe.whitelist()
def test_erp_connection(connection_name: str) -> dict:
    if not frappe.has_permission("Alpha ERP Connection", "write", connection_name):
        frappe.throw("Not permitted to test ERP connection", frappe.PermissionError)
    return test_connection(connection_name)
