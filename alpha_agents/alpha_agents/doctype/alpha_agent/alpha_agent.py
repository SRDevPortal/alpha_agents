import re

import frappe
from frappe.model.document import Document


class AlphaAgent(Document):
    def validate(self) -> None:
        if not self.agent_key:
            self.agent_key = self._make_agent_key()
        self.agent_key = self._clean_key(self.agent_key)
        self.agent_queue = f"alpha_agent_{self.agent_key.replace('-', '_')}"

    def _make_agent_key(self) -> str:
        base = self.agent_name or self.agent_email or "agent"
        key = self._clean_key(base)
        candidate = key
        counter = 2
        while frappe.db.exists("Alpha Agent", candidate) and candidate != self.name:
            candidate = f"{key}-{counter}"
            counter += 1
        return candidate

    @staticmethod
    def _clean_key(value: str) -> str:
        key = re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")
        return key or "agent"
