frappe.ui.form.on("Employee Intake Form", {
    refresh(frm) {
        const editableByHR = frm.doc.docstatus === 0 && !frm.doc.created_employee &&
            frappe.user.has_role("HR Manager");

        // Retain the existing internal Aadhaar field. Only HR drafts get an editable control.
        if (frm.fields_dict.aadhaar_number) {
            frm.set_df_property("aadhaar_number", "read_only", editableByHR ? 0 : 1);
        }
        if (frm.is_new() || !editableByHR) return;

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
