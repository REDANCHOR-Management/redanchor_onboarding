// Shared native dialog. Request IDs stay internal; codes never enter frm.doc or storage.
window.redanchor_owner_authorization = async function(frm) {
  if (frm.is_dirty() || frm.is_new()) return frappe.msgprint(__("Save this record first."));
  if (frm.__owner_approval_open) return;
  frm.__owner_approval_open = true;
  const base = "redanchor_onboarding.owner_authorization.runtime.";
  let current, serverTime, receivedAt, timer, busy = false;
  const receive = value => {
    current = value;
    serverTime = Number(value.server_now);
    receivedAt = performance.now();
  };
  try {
    receive((await frappe.call({method:base+"request_authorization", type:"POST",
      args:{action_id:"PCR_BANK_UNLOCK", target:frm.doc.name}})).message);
  } catch (error) { frm.__owner_approval_open = false; throw error; }
  const dialog = new frappe.ui.Dialog({title:__("Approval Code Locked"), fields:[
    {fieldname:"details", fieldtype:"HTML"}, {fieldname:"code_input", fieldtype:"HTML"}
  ], primary_action_label:__("Verify and unlock"), async primary_action() {
    if (busy || current.state !== "Pending" || secondsLeft() <= 0) return;
    const password = input.val();
    input.val("");
    if (!/^[0-9]{6}$/.test(password)) return frappe.msgprint(__("Enter the six-digit approval code."));
    await run("verify_and_execute", {request_id:current.name, password});
    if (current.state === "Consumed") { dialog.hide(); await frm.reload_doc(); }
  }});
  const details = dialog.fields_dict.details.$wrapper;
  $('<p class="mb-3">').text(current.effect).appendTo(details);
  const approver = $('<p class="mb-1">').appendTo(details);
  const status = $('<p class="mb-1" aria-live="polite">').appendTo(details);
  const countdown = $('<p class="text-muted mb-2">').appendTo(details);
  const notice = $('<p class="text-muted small mb-0">').appendTo(details);
  const codeWrapper = dialog.fields_dict.code_input.$wrapper;
  $('<label class="control-label">').text(__("Six-digit approval code")).appendTo(codeWrapper);
  // Plain native HTML input avoids Frappe's Password strength meter. The POST argument remains password.
  const input = $('<input type="password" class="form-control" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code" aria-label="Six-digit approval code">').appendTo(codeWrapper);
  input.on("input", () => input.val(input.val().replace(/[^0-9]/g, "").slice(0, 6)));
  // Native footer keeps Resend and Verify on one baseline, with standard dialog padding.
  const resend = dialog.get_secondary_btn();
  dialog.set_secondary_action_label(__("Resend Code"));
  dialog.set_secondary_action(async () => {
    if (!busy && (current.state === "Expired" || (current.state === "Pending" && secondsLeft() <= 0))) {
      input.val(""); await run("resend_authorization", {request_id:current.name});
    }
  });
  function secondsLeft() {
    // Persisted server expiry + elapsed monotonic time; opening the dialog never starts a new validity period.
    return Math.max(0, Math.ceil(Number(current.expires) - serverTime - (performance.now()-receivedAt)/1000));
  }
  function render() {
    const left = secondsLeft();
    const expired = current.state === "Expired" || (current.state === "Pending" && left <= 0);
    const active = current.state === "Pending" && left > 0;
    const remaining = String(Math.floor(left/60)).padStart(2,"0")+":"+String(left%60).padStart(2,"0");
    approver.text(__("Approval code shared with:")+" "+current.approver_name);
    status.text(expired ? __("Previous approval code expired") : __(current.state));
    countdown.text(active ? __("Code expires in")+" "+remaining : "");
    notice.text(current.message || (expired ? "" : current.outcome || ""));
    resend.text(active ? __("Resend Code")+" ("+remaining+")" : __("Resend Code"));
    resend.prop("disabled", busy || !expired);
    input.prop("disabled", busy || !active);
    if (!active) input.val("");
    dialog.get_primary_btn().prop("disabled", busy || !active);
  }
  async function run(method, args) {
    busy = true; render();
    try { receive((await frappe.call({method:base+method, type:"POST", args, freeze:true})).message); }
    catch { frappe.msgprint(__("Authorization was not confirmed. Reopen to check its status.")); }
    finally { busy = false; render(); }
  }
  dialog.onhide = () => { clearInterval(timer); input.val(""); frm.__owner_approval_open = false; };
  render(); dialog.show(); timer = setInterval(render, 500);
};
