frappe.ui.form.on("Employee", {
    refresh(frm) {
        renderBankUnlock(frm);
    }
});

function renderBankUnlock(frm) {
    const label = __("Unlock Bank Details");
    const employee = frm.doc.name;
    const waiting = frm.pcrUnlockAttempt === employee;
    const unresolved = frm.pcrUnlockUnresolved === employee;
    const locked = Boolean(frm.doc.custom_bank_lock || waiting || unresolved);
    for (const field of ["bank_ac_no", "ifsc_code"]) {
        frm.set_df_property(field, "read_only", locked ? 1 : 0);
    }
    frm.remove_custom_button(label);
    if (!frm.doc.custom_bank_lock || waiting || unresolved || frm.is_new()) return;

    frm.add_custom_button(label, () => {
        if (frm.is_dirty()) {
            frappe.msgprint(__("Save your changes before unlocking bank details."));
            return;
        }
        frappe.confirm(
            __("Unlocking will reset bank verification and payment clearance. Do you want to continue?"),
            () => unlockBankAfterConfirmation(frm, employee)
        );
    });
}

async function unlockBankAfterConfirmation(frm, employee) {
    if (frm.doc.name !== employee || !frm.doc.custom_bank_lock ||
        frm.pcrUnlockAttempt === employee || frm.is_dirty()) return;
    if (!frappe.ui.form.check_mandatory(frm)) return;

    if (frappe.boot.owner_otp_enabled && frappe.boot.owner_otp_pilot_employee === employee) {
        await redanchor_owner_authorization(frm);
        return;
    }

    frm.pcrUnlockAttempt = employee;
    renderBankUnlock(frm);
    let timer;
    let saveConfirmed = false;
    let readBack = false;
    try {
        await frm.set_value("custom_bank_lock", 0);
        await new Promise((resolve, reject) => {
            const fail = () => reject(new Error("Unlock save was not confirmed."));
            timer = setTimeout(fail, 30000);
            frm.save("Save", response => response && !response.exc ? resolve() : fail(), null, fail);
        });
        saveConfirmed = true;
    } catch {
        // Read the server state even when the save response is uncertain.
    } finally {
        if (timer) clearTimeout(timer);
        if (frm.doc.name === employee) {
            try {
                await frm.reload_doc();
                readBack = true;
            } catch {
                frm.pcrUnlockUnresolved = employee;
            }
        }
        if (frm.pcrUnlockAttempt === employee) frm.pcrUnlockAttempt = null;
        if (frm.doc.name === employee) {
            if (readBack) frm.pcrUnlockUnresolved = null;
            renderBankUnlock(frm);
            if (saveConfirmed && readBack && !frm.doc.custom_bank_lock && !frm.doc.custom_payment_clearance) {
                frappe.show_alert(__("Bank details unlocked. Reverification required."));
            } else {
                frappe.msgprint(__("Unlock could not be confirmed. Review the saved bank status before continuing."));
            }
        }
    }
}
