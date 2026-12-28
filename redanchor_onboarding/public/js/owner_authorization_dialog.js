// Replace the existing unlock callback; do not add a second Unlock button.
// Include through hooks only after release. No code is saved in frm.doc/localStorage.
window.redanchor_owner_authorization = async function(frm) {
  if (frm.is_dirty() || frm.is_new()) return frappe.msgprint(__("Save this record first."));
  const base = "redanchor_onboarding.owner_authorization.runtime.";
  let current = (await frappe.call({method:base+"request_authorization", type:"POST",
    args:{action_id:"PCR_BANK_UNLOCK", target:frm.doc.name}})).message;
  const dialog = new frappe.ui.Dialog({title:__("Owner authorization"), fields:[
    {fieldname:"details", fieldtype:"HTML"},
    {fieldname:"password", fieldtype:"Password", label:__("Six-digit approval code"), reqd:1}
  ], primary_action_label:__("Verify and unlock"), async primary_action(values) {
    const password = values.password;
    dialog.set_value("password", "");
    try {
      current = (await frappe.call({method:base+"verify_and_execute",type:"POST",
        args:{request_id:current.name,password}, freeze:true})).message;
      render();
      if(current.state === "Consumed") {dialog.hide(); await frm.reload_doc();}
    } catch { frappe.msgprint(__("Authorization was not confirmed. Refresh status before retrying.")); }
  }});
  function render(){
    dialog.fields_dict.details.$wrapper.empty().append(
      $("<p>").text(current.name+" · "+current.state),
      $("<p>").text(current.effect),
      $("<p>").text(__("Expires")+": "+new Intl.DateTimeFormat("en-IN",{
        dateStyle:"medium",timeStyle:"medium",timeZone:"Asia/Kolkata"
      }).format(new Date(current.expires*1000))+" IST"),
      $("<p>").text(current.message||""));
    dialog.get_primary_btn().prop("disabled",current.state!=="Pending");
  }
  dialog.add_custom_action(__("Refresh code"), async()=>{
    current=(await frappe.call({method:base+"resend_authorization",type:"POST",
      args:{request_id:current.name}})).message;
    dialog.set_value("password", ""); render();
  });
  dialog.add_custom_action(__("Check status"), async()=>{
    current=(await frappe.call({method:base+"get_authorization_status",type:"POST",
      args:{request_id:current.name}})).message; render();
  });
  dialog.onhide=()=>dialog.set_value("password", "");
  render(); dialog.show();
};
