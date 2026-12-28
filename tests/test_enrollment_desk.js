// Exercise the real Desk script against a blank fictional form with the older draft controls.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync("redanchor_onboarding/public/js/enrollment_intake.js", "utf8");

class Element {
    constructor(tag) { this.tag = tag; this.children = []; }
    append(...children) { this.children.push(...children); }
    replaceChildren() { this.children = []; }
    setAttribute() {}
    addEventListener(event, handler) { this[event] = handler; }
    querySelector(tag) { return this.children.find(item => item.tag === tag); }
}

async function desk(enabled, pcr, isHR=true) {
    const panel = new Element("div");
    const api = [], alerts = [], options = {enabled, pcr_available:pcr,
        documents:[{id:"image", name:"sample.png", photo:true}]};
    let form, upload;
    const frappe = {
        ui: {
            form:{on: (dt, events) => { assert.equal(dt, "Employee Intake Form"); form = events; }},
            FileUploader: class {constructor(settings) { upload = settings; }},
        },
        user:{has_role: name => isHR && name === "HR Manager"},
        show_alert: data => alerts.push(data.message),
        call: async request => {
            api.push(request);
            if (request.method.endsWith(".enrollment_options")) return {message:options};
            if (request.method.endsWith(".scan_documents")) return {message:{
                suggestions:{first_name:"Mira", last_name:"Sample", ifsc:"ZZZZ0TEST01"},
                documents:[{status:"Review"}], aadhaar_selected:true,
                review_state:{custom_enrollment_aadhaar_file:"image", custom_enrollment_aadhaar_digest:"batch",
                    custom_offline_aadhaar_verified:0, modified:"new-version"},
            }};
            if (request.method.endsWith(".create_enrollment_employee")) return {message:{
                employee:"SYNTHETIC", bank_revision:"reviewed", pcr_available:pcr,
            }};
            assert.equal(request.method, "pcr_request_enrollment_bank_check");
            return {message:{bank_revision:"stale",status:"Yes"}};
        },
    };
    vm.runInNewContext(script, {document:{createElement:name=>new Element(name)},
        Option:class {}, frappe, __:(s, args=[])=>s.replace("{0}", args[0])});
    const buttons = new Map(["Save Draft","Review Scan Preview","Upload approved scan copy",
        "View scan suggestions","Approve & Create Employee"].map(key=>[key,true]));
    const fields = Object.fromEntries(["custom_enrollment_documents","custom_hr_first_name","custom_hr_last_name",
        "aadhaar_number","ifsc_code","custom_enrollment_bank_holder","bank_account_number","custom_scan_copy",
        "ocr_extracted_data_section","ai_output_json","pan_number","aadhaar_card"].map(key=>[key,{hidden:1,read_only:1}]));
    fields.custom_enrollment_documents.$wrapper = [panel];
    const doc = {name:"DRAFT",docstatus:0,modified:"initial",custom_hr_last_name:"HR edit",custom_offline_aadhaar_verified:1};
    const frm = {doctype:"Employee Intake Form", doc, fields_dict:fields, perm:[{write:1}],
        is_dirty:()=>false, is_new:()=>false, reload_doc:async()=>{}, refresh_field:()=>{},
        set_df_property:(key, prop, value)=>{if(fields[key]) fields[key][prop]=value;},
        toggle_display:(keys,show)=>keys.forEach(k=>frm.set_df_property(k,"hidden",show?0:1)),
        toggle_enable:(keys,enable)=>keys.forEach(k=>frm.set_df_property(k,"read_only",enable?0:1)),
        set_value:async values=>Object.assign(doc,values),
        add_custom_button:(key,fn)=>buttons.set(key,fn),remove_custom_button:key=>buttons.delete(key)};
    await form.refresh(frm);
    return {fields,buttons,api,doc,panel,alerts,upload:()=>upload};
}

(async()=>{
    const old = await desk(false,false);
    assert(old.buttons.has("Approve & Create Employee") && old.buttons.has("Save Draft"));
    assert(!old.buttons.has("Upload approved scan copy") && !old.buttons.has("Review Scan Preview"));
    assert.equal((await desk(true,true,false)).api.length,0);
    const hr = await desk(true,false);
    assert.deepEqual([...hr.buttons.keys()],["Save Draft","Create & Verify Later"]);
    assert.equal(hr.fields.ocr_extracted_data_section.hidden,0);
    for(const key of ["aadhaar_number","bank_account_number","custom_enrollment_bank_holder","ifsc_code","pan_number"]){
        assert.equal(hr.fields[key].hidden,0);
        assert.equal(hr.fields[key].read_only,0);
    }
    assert.equal(hr.fields.ai_output_json.hidden,1);
    const [upload,scan] = hr.panel.querySelector("div").children;
    await upload.click();
    assert(!hr.upload().make_attachments_public && !hr.upload().allow_toggle_private && !hr.upload().allow_web_link);
    assert.equal(scan.textContent,"Scan Documents");
    await scan.click();
    assert.equal(hr.doc.custom_hr_first_name,"Mira");
    assert.equal(hr.doc.custom_hr_last_name,"HR edit");
    assert.equal(hr.doc.custom_offline_aadhaar_verified,0);
    assert.equal(hr.doc.custom_enrollment_aadhaar_digest,"batch");
    await hr.buttons.get("Create & Verify Later")();
    assert.equal(hr.api.at(-1).args.reviewed_modified,"new-version");
    assert.equal(hr.api.at(-1).args.bank_mode,"later");
    assert.match(hr.alerts.at(-1),/Pending/);
    const ready = await desk(true,true);
    await ready.buttons.get("Create & Verify Bank Now")();
    assert.deepEqual(Object.keys(ready.api.at(-1).args).sort(),["bank_revision","employee_id"]);
    assert.match(ready.alerts.at(-1),/Pending/);
    console.log("PASS | draft fallback, HR-only visibility, private upload, review sync, Later, gated Now");
})().catch(e=>{console.error(e);process.exitCode=1;});
