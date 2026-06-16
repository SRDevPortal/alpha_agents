frappe.ui.form.on("Alpha ERP Connection", {
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Test Connection"), () => {
				frappe.call({
					method: "alpha_agents.api.erp.test_erp_connection",
					args: { connection_name: frm.doc.name },
					freeze: true,
					callback() {
						frm.reload_doc();
					},
				});
			});
		}
	},
});
