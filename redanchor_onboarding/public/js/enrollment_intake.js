(() => {
    const api = "redanchor_onboarding.enrollment_documents.";
    const pilotFields = ["custom_scan_copy", "custom_scan_status", "custom_scan_suggestions"];
    const formerUploads = ["aadhaar_card", "aadhaar_card_back", "bank_passbook__cancelled_cheque", "pan_card", "latest_salary_slip"];
    const manualFields = ["aadhaar_number", "aadhaar_address", "bank_name", "bank_account_number",
        "ifsc_code", "pan_number", "custom_enrollment_bank_holder", "custom_enrollment_pin_code"];
    const area = "custom_enrollment_documents";
    const fields = {
        first_name: "custom_hr_first_name", middle_name: "custom_hr_middle_name",
        last_name: "custom_hr_last_name", date_of_birth: "custom_hr_full_dob",
        gender: "custom_hr_gender", address: "aadhaar_address", pin_code: "custom_enrollment_pin_code",
        aadhaar_number: "aadhaar_number", account_holder: "custom_enrollment_bank_holder",
        account_number: "bank_account_number", ifsc: "ifsc_code", pan: "pan_number",
    };

    function hide(frm, names) {
        for (const name of names) {
            if (frm.fields_dict[name]) frm.set_df_property(name, "hidden", 1);
        }
    }

    function button(label, run, primary=false) {
        const control = document.createElement("button");
        control.type = "button";
        control.className = primary ? "btn btn-primary btn-sm" : "btn btn-default btn-sm";
        control.textContent = __(label);
        control.addEventListener("click", async () => {
            control.disabled = true;
            try {
                await run();
            } finally {
                control.disabled = false;
            }
        });
        return control;
    }

    function note(parent, value) {
        const text = document.createElement("p");
        text.className = "text-muted small";
        text.textContent = value;
        parent.append(text);
        return text;
    }

    async function call(method, frm, extra={}, options={}) {
        const response = await frappe.call({
            method: api + method,
            type: "POST",
            args: {docname: frm.doc.name, reviewed_modified: frm.doc.modified, ...extra},
            ...options,
        });
        return response.message;
    }

    function syncReview(frm, result) {
        const state = result.review_state;
        if (!state) return;
        // db_set advances the draft version. Keep Desk and the next native Save on the same revision.
        for (const key of ["modified", "modified_by", "custom_enrollment_aadhaar_file",
            "custom_enrollment_aadhaar_digest", "custom_enrollment_review_ticket",
            "custom_offline_aadhaar_verified"]) frm.doc[key] = state[key];
        frm.refresh_field("custom_offline_aadhaar_verified");
    }

    async function reconcileFieldSheet(frm, result) {
        if (!result.review_ticket) return;
        const request = {docname: frm.doc.name, ticket: result.review_ticket};
        for (let attempt = 0; attempt < 5; attempt++) {
            await new Promise(resolve => setTimeout(resolve, 2500));
            try {
                const response = await frappe.call({
                    method: "redanchor_onboarding.enrollment_review.read_field_sheet_result",
                    args: request, quiet: true,
                });
                const answer = response.message;
                if (answer?.phase === "Done") {
                    for (const field of ["first_name", "middle_name", "last_name", "full_name", "date_of_birth", "gender"]) {
                        if (!answer.suggestions?.[field]) delete result.suggestions[field];
                    }
                    return;
                }
                if (answer?.phase === "Unavailable") return;
            } catch {
                return;
            }
        }
    }

    async function showSuggestions(frm, result, feedback) {
        const copy = result.suggestions ?? {};
        const updated = {};
        let preserved = false;
        for (const [key, name] of Object.entries(fields)) {
            if (!copy[key] || !frm.fields_dict[name]) continue;
            if (!frm.doc[name]) updated[name] = copy[key];
            else if (frm.doc[name] !== copy[key]) preserved = true;
        }
        if (copy.address && !frm.doc.custom_intake_permanent_address && frm.fields_dict.custom_intake_permanent_address) {
            updated.custom_intake_permanent_address = copy.address;
        }
        if (Object.keys(updated).length) await frm.set_value(updated);
        const context = [__("Review the suggestions and complete any missing details.")];
        if (preserved) context.push(__("Existing entries were kept. Check them against the documents."));
        if (result.uncertain?.length) context.push(__("Details that differed across documents need manual review."));
        if (copy.full_name && !copy.first_name) context.push(__("Name as printed: {0}", [copy.full_name]));
        if (result.documents?.some(file => file.status !== "Review")) {
            context.push(__("Some files need a clearer photo or manual entry."));
        }
        feedback.textContent = context.join(" ");
    }

    async function createEmployee(frm, bankMode) {
        if (frm.is_dirty()) {
            await frm.save();
            if (frm.is_dirty() || frm.is_new()) return;
        }
        const result = await call("create_enrollment_employee", frm, {bank_mode: bankMode}, {freeze:true});
        if (!result?.employee) return;
        let status = "Pending";
        if (bankMode === "now" && result.bank_revision && result.pcr_available) {
            try {
                const pcr = await frappe.call({
                    method: "pcr_request_enrollment_bank_check", type: "POST", quiet: true,
                    args: {employee_id: result.employee, bank_revision: result.bank_revision},
                });
                const response = pcr.message;
                if (response?.bank_revision === result.bank_revision && ["Yes", "No"].includes(response.status)) {
                    status = response.status === "Yes" ? "Verified" : "Needs manual review";
                }
            } catch {
                status = "Pending";
            }
        }
        await frm.reload_doc();
        frappe.show_alert({message: __("Inactive Employee created. Bank verification: {0}", [__(status)])});
    }

    async function loadPanel(frm) {
        const original = frm.doc.name;
        const response = await frappe.call({method: api + "enrollment_options", args: {docname: original}});
        if (original !== frm.doc.name || !response.message?.enabled || frm.doc.docstatus !== 0 || frm.doc.created_employee) return;
        const data = response.message;
        hide(frm, formerUploads);
        // The older draft script hides this entire section. Show only reviewed HR inputs.
        hide(frm, ["uan_number", "esic_number", "ocr_raw_text", "ocr_process_status", "ocr_process_log",
            "ai_output_json", "ai_processing_log", "final_verified_json", "ai_feedback_notes", "photo_processing_notes"]);
        frm.toggle_display([area, "ocr_extracted_data_section", ...manualFields], true);
        frm.toggle_enable(manualFields, true);
        frm.set_df_property("ocr_extracted_data_section", "label", __("Identity and bank details"));
        const messages = frm.layout?.message;
        messages?.children(".form-message").filter(function () {
            return this.textContent.includes(__("Draft saved. Use Approve & Create Employee after HR review.")) ||
                this.textContent.trim() === __("Submit this document to confirm");
        }).children("div").text(__("Review all details before creating an Inactive Employee."));
        frm.remove_custom_button(__("Approve & Create Employee"));
        const panel = frm.fields_dict[area].$wrapper[0];
        panel.replaceChildren();
        note(panel, __("Aadhaar photo required. Upload bank proof if you have it, or enter the bank details. PAN is optional."));
        const uploader = button("Upload Documents", async () => {
            if (frm.is_dirty()) await frm.save();
            if (frm.is_dirty() || frm.doc.name !== original) return;
            new frappe.ui.FileUploader({
                doctype: frm.doctype, docname: frm.doc.name, fieldname: area,
                make_attachments_public: false, allow_multiple: true,
                disable_file_browser: true, allow_web_link: false, allow_google_drive: false,
                allow_toggle_private: false, allow_toggle_optimize: false,
                restrictions: {allowed_file_types: [".jpg", ".jpeg", ".png", ".pdf"], max_file_size: 8388608, max_number_of_files: 6},
                on_success: () => frm.reload_doc(),
            });
        });
        const scanner = button("Scan Documents", async () => {
            if (frm.is_dirty()) {
                await frm.save();
                if (frm.is_dirty() || frm.is_new()) return;
            }
            const result = await call("scan_documents", frm, {}, {freeze:true});
            if (result && original === frm.doc.name) {
                syncReview(frm, result);
                if (result.review_ticket) feedback.textContent = __("Checking the readable fields.");
                await reconcileFieldSheet(frm, result);
                if (original !== frm.doc.name || frm.doc.modified !== result.review_state.modified) return;
                await showSuggestions(frm, result, feedback);
                const manual = panel.querySelector("select");
                if (manual) manual.hidden = Boolean(result.aadhaar_selected);
            }
        }, true);
        scanner.disabled = !data.documents?.length;
        const actions = document.createElement("div");
        actions.className = "d-flex flex-wrap gap-2 mb-2";
        actions.append(uploader, scanner);
        panel.append(actions);
        if (data.documents?.length) {
            const list = document.createElement("ul");
            list.className = "small";
            for (const file of data.documents) {
                const row = document.createElement("li");
                row.textContent = file.name;
                list.append(row);
            }
            panel.append(list);
        }
        const feedback = note(panel, data.aadhaar_selected ? __("Aadhaar photo selected.") : "");
        if (data.documents?.some(file => file.photo)) {
            const field = document.createElement("select");
            field.className = "form-control input-xs mb-2";
            field.hidden = Boolean(data.aadhaar_selected);
            field.setAttribute("aria-label", __("Choose Aadhaar photo for manual entry"));
            field.append(new Option(__("Choose Aadhaar photo for manual entry"), ""));
            for (const file of data.documents.filter(file => file.photo)) {
                field.append(new Option(file.name, file.id));
            }
            field.addEventListener("change", async () => {
                if (!field.value) return;
                const selected = field.value;
                if (frm.is_dirty()) {
                    await frm.save();
                    if (frm.is_dirty()) return;
                }
                const confirmed = await call("confirm_aadhaar_photo", frm, {file_id: selected});
                if (confirmed?.aadhaar_selected && frm.doc.name === original) {
                    syncReview(frm, confirmed);
                    feedback.textContent = __("Aadhaar photo selected. Verify the details before approving.");
                    field.hidden = true;
                }
            });
            panel.append(field);
        }
        if (data.pcr_available) {
            frm.add_custom_button(__("Create & Verify Bank Now"), () => createEmployee(frm, "now"));
        } else {
            note(panel, __("Bank verification will remain pending. The new Employee will be inactive."));
        }
        frm.add_custom_button(__("Create & Verify Later"), () => createEmployee(frm, "later"));
    }

    frappe.ui.form.on("Employee Intake Form", {
        async refresh(frm) {
            hide(frm, [...pilotFields, area, "custom_enrollment_bank_holder", "custom_enrollment_pin_code"]);
            frm.fields_dict[area]?.$wrapper?.[0]?.replaceChildren();
            for (const label of ["Upload approved scan copy", "View scan suggestions", "Review Scan Preview",
                "Create & Verify Bank Now", "Create & Verify Later"]) {
                frm.remove_custom_button(__(label));
            }
            if (frm.is_new() || frm.doc.docstatus !== 0 || frm.doc.created_employee ||
                !frm.perm?.[0]?.write ||
                !frappe.user.has_role("HR Manager") || !frm.fields_dict[area]) return;
            await loadPanel(frm);
        },
        aadhaar_number(frm) {
            if (frm.doc.custom_enrollment_aadhaar_digest && !frm.doc.created_employee &&
                frm.doc.docstatus === 0 && frm.doc.custom_offline_aadhaar_verified) {
                return frm.set_value("custom_offline_aadhaar_verified", 0);
            }
        }
    });
})();
