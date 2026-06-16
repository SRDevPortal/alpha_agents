from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin
from urllib.parse import urlparse

import frappe
import requests
from frappe.utils import now


def get_connection(name: str):
    if not name or not frappe.db.exists("Alpha ERP Connection", name):
        frappe.throw("Valid ERP connection is required")
    connection = frappe.get_doc("Alpha ERP Connection", name)
    if not connection.enabled:
        frappe.throw("ERP connection is disabled")
    return connection


def request(connection_name: str, method: str, path: str, **kwargs):
    connection = get_connection(connection_name)
    _validate_erp_url(connection.erp_url)
    url = urljoin(connection.erp_url.rstrip("/") + "/", path.lstrip("/"))
    response = requests.request(method, url, headers=_headers(connection), timeout=kwargs.pop("timeout", 30), **kwargs)
    response.raise_for_status()
    if response.content:
        return response.json()
    return {}


def test_connection(connection_name: str) -> dict:
    connection = get_connection(connection_name)
    try:
        result = request(connection.name, "GET", "/api/method/frappe.auth.get_logged_user")
        frappe.db.set_value(
            "Alpha ERP Connection",
            connection.name,
            {"test_status": "Success", "last_tested_at": now(), "last_error": ""},
        )
        return {"ok": True, "response": result}
    except Exception as exc:
        frappe.db.set_value(
            "Alpha ERP Connection",
            connection.name,
            {"test_status": "Failed", "last_tested_at": now(), "last_error": str(exc)},
        )
        raise


def create_issue(connection_name: str, subject: str, description: str, **extra) -> dict:
    payload = {
        "doctype": "Issue",
        "subject": subject,
        "description": description,
    }
    payload.update({key: value for key, value in extra.items() if value is not None})
    return request(connection_name, "POST", "/api/resource/Issue", json=payload)


def _headers(connection) -> dict:
    if connection.auth_type == "API Key/Secret":
        api_key = connection.get_password("api_key") or ""
        api_secret = connection.get_password("api_secret") or ""
        if not api_key or not api_secret:
            frappe.throw("ERP API key and secret are required")
        return {"Authorization": f"token {api_key}:{api_secret}"}

    token = connection.get_password("access_token") or ""
    if not token:
        frappe.throw("ERP access token is required")
    if connection.auth_type == "Token":
        return {"Authorization": f"token {token}"}
    return {"Authorization": f"Bearer {token}"}


def _validate_erp_url(value: str) -> None:
    parsed = urlparse(value or "")
    if parsed.scheme != "https" or not parsed.hostname:
        frappe.throw("ERP URL must be a valid HTTPS URL")

    if frappe.conf.get("alpha_agents_allow_private_erp_urls"):
        return

    try:
        addresses = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror:
        frappe.throw("ERP URL hostname could not be resolved")

    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            frappe.throw("ERP URL cannot resolve to a private or local network address")
