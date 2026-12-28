frappe.ui.form.on("OTP Authorization Register", {refresh(frm) {
  if (frm.doc.state === "Pending" && frappe.session.user === "info@redanchor.in") {
    frm.add_custom_button(__("Revoke request"), async () => {
      await frappe.call({method:"redanchor_onboarding.owner_authorization.runtime.revoke_authorization",
        type:"POST",args:{request_id:frm.doc.name}});
      await frm.reload_doc();
    });
  }
}});
