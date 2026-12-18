frappe.ui.form.on("Employee Intake Form", {
    refresh(frm) {
        if (frm.is_new() || frm.doc.docstatus !== 0 || frm.doc.created_employee ||
            !frappe.user.has_role("HR Manager")) return;

        frm.add_custom_button(__("Approve & Create Employee"), () => {
            if (frm.is_dirty()) {
                frappe.msgprint(__("Save and review the final details before approving."));
                return;
            }
            frappe.confirm(__("Create one Employee from this reviewed intake?"), () => {
                frappe.call({
                    method: "redanchor_onboarding.approval.approve_and_create_employee",
                    type: "POST",
                    args: {docname: frm.doc.name, reviewed_modified: frm.doc.modified},
                    freeze: true
                }).then(() => frm.reload_doc());
            });
        });
    }
});
