frappe.ui.form.on("Employee Intake Form", {
    refresh(frm) {
        const editableByHR = frm.doc.docstatus === 0 && !frm.doc.created_employee &&
            frappe.user.has_role("HR Manager");

        // Retain the existing internal Aadhaar field. Only HR drafts get an editable control.
        if (frm.fields_dict.aadhaar_number) {
            frm.set_df_property("aadhaar_number", "read_only", editableByHR ? 0 : 1);
        }
        if (frm.is_new() || !editableByHR) return;

        if (frm.doc.custom_scan_copy && frm.doc.custom_scan_status !== "Scanning") {
            frm.add_custom_button(__("Review Scan Preview"), () => review_fictional_scan(frm));
        }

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

function review_fictional_scan(frm) {
    if (frm.is_dirty()) {
        frappe.msgprint(__("Save the intake before preparing the preview."));
        return;
    }

    const boxFields = [
        ["name_box", "Name area", 1],
        ["dob_box", "Full birth date area (optional)", 0],
        ["identifier_box", "Exclude identifier area", 1],
        ["code_box", "Exclude machine-readable code area", 1]
    ];
    const dialog = new frappe.ui.Dialog({
        title: __("Prepare Fictional Scan Preview"),
        fields: boxFields.map(([fieldname, label, reqd]) => ({
            fieldname, label: __(label), reqd, fieldtype: "Data",
            description: __("Original image pixels: left, top, right, bottom")
        })),
        primary_action_label: __("Show Preview"),
        async primary_action(values) {
            const regions = {};
            for (const [key] of boxFields) {
                const value = (values[key] || "").trim();
                if (value && !/^\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*\d+$/.test(value)) {
                    frappe.msgprint(__("Enter four whole pixel coordinates for each region."));
                    return;
                }
                regions[key] = value ? value.split(",").map(Number) : null;
            }
            const {message: preview} = await frappe.call({
                method: "redanchor_onboarding.upload_trigger.prepare_scan_preview",
                type: "POST",
                args: {docname: frm.doc.name, regions: JSON.stringify(regions)},
                freeze: true
            });
            dialog.hide();
            show_fictional_preview(frm, preview);
        }
    });
    dialog.show();
}

function show_fictional_preview(frm, preview) {
    const dialog = new frappe.ui.Dialog({
        title: __("Review Exact Scan Image"),
        fields: [{fieldname: "preview_image", fieldtype: "HTML"}],
        primary_action_label: __("Approve This Preview"),
        async primary_action() {
            await frappe.call({
                method: "redanchor_onboarding.upload_trigger.approve_scan_preview",
                type: "POST",
                args: {docname: frm.doc.name, revision: preview.revision, digest: preview.sha256},
                freeze: true
            });
            dialog.hide();
            frm.reload_doc();
        }
    });
    const image = document.createElement("img");
    image.alt = __("Prepared fictional scan showing the selected name and birth date");
    image.style.maxWidth = "100%";
    dialog.fields_dict.preview_image.$wrapper.append(image);
    dialog.show();
    const button = dialog.get_primary_btn();
    button.prop("disabled", true);
    image.onload = () => button.prop("disabled", false);
    image.src = "data:image/png;base64," + preview.data;
}
