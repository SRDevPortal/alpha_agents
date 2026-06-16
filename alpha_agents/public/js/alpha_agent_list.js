frappe.listview_settings["Alpha Agent"] = {
	add_fields: ["enabled", "agent_queue", "agent_email"],
	get_indicator(doc) {
		return doc.enabled
			? [__("Enabled"), "green", "enabled,=,1"]
			: [__("Disabled"), "gray", "enabled,=,0"];
	},
	onload(listview) {
		listview.page.add_actions_menu_item(__("Enable Agents"), () => {
			toggle_agents(listview, 1);
		});
		listview.page.add_actions_menu_item(__("Disable Agents"), () => {
			toggle_agents(listview, 0);
		});
	},
};

function toggle_agents(listview, enabled) {
	const names = listview.get_checked_items().map((item) => item.name);
	if (!names.length) {
		frappe.msgprint(__("Select one or more agents first."));
		return;
	}

	frappe.call({
		method: "alpha_agents.api.agent.toggle_agents",
		args: { agents: names, enabled },
		freeze: true,
		callback() {
			listview.refresh();
		},
	});
}
