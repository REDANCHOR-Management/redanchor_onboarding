// Isolated native-dialog contract, synthetic data and fake Frappe transport only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('redanchor_onboarding/public/js/owner_authorization_dialog.js','utf8');
let clock=1000, interval, dialog, elements=[], calls=[], reply;
class Element {
  constructor(html='') {this.html=html;this.content='';this.value='';this.props={};this.events={};elements.push(this);}
  appendTo(){return this;}
  text(value){if(value===undefined)return this.content;this.content=value;return this;}
  val(value){if(value===undefined)return this.value;this.value=value;return this;}
  prop(key,value){this.props[key]=value;return this;}
  on(event,fn){this.events[event]=fn;return this;}
}
const $=html=>new Element(html);
const context={window:{}, $, performance:{now:()=>clock*1000}, __:x=>x,
  setInterval:fn=>{interval=fn;return 1;},clearInterval:()=>{interval=null;},
  frappe:{msgprint:()=>{},call:async options=>{calls.push(options);return {message:{...reply,server_now:clock}};},
    ui:{Dialog:class {
      constructor(options){this.options=options;this.fields_dict={details:{$wrapper:$('details')},code_input:{$wrapper:$('code')}};this.primary=$('primary');this.secondary=$('native-secondary');dialog=this;}
      get_primary_btn(){return this.primary;} get_secondary_btn(){return this.secondary;}
      set_secondary_action_label(label){this.secondary.text(label);}
      set_secondary_action(fn){this.secondary.on('click',fn);}
      show(){} hide(){this.onhide();}
    }}}};
vm.runInNewContext(source,context);
const frm={is_dirty:()=>false,is_new:()=>false,doc:{name:'SYNTHETIC-A'},reload_doc:async()=>{}};
const open=()=>context.window.redanchor_owner_authorization(frm);
const input=()=>elements.findLast(e=>e.html.includes('type="password"'));
const resend=()=>dialog.secondary;
(async()=>{
  reply={name:'INTERNAL-REQUEST-REFERENCE',state:'Pending',expires:1600,effect:'Synthetic approved effect',generation:1,approver_name:'Synthetic Owner'};
  await open();assert.equal(dialog.options.title,'Approval Code Locked');
  const recipientIndex=elements.findIndex(e=>e.content==='Approval code shared with: Synthetic Owner');
  const pendingIndex=elements.findIndex(e=>e.content==='Pending');
  assert(recipientIndex>=0 && recipientIndex<pendingIndex);
  assert.equal(resend().html,'native-secondary');
  assert(dialog.options.fields.every(f=>f.fieldtype==='HTML'));
  assert(!elements.some(e=>e.content.includes('INTERNAL-REQUEST-REFERENCE')||e.content.includes('Weak')));
  assert(resend().props.disabled);assert(resend().content.endsWith('(10:00)'));
  clock=1075;interval();assert(resend().content.endsWith('(08:45)'));
  input().val('12a34567');input().events.input();assert.equal(input().val(),'123456');
  dialog.hide();assert.equal(input().val(),'');clock=1105;await open();
  assert.equal(calls.length,2);assert(calls.every(c=>c.method.endsWith('request_authorization')));
  assert(resend().content.endsWith('(08:15)')); // original server expiry, never a fresh ten minutes
  clock=1600;interval();assert(input().props.disabled);assert(dialog.primary.props.disabled);assert(!resend().props.disabled);
  await dialog.options.primary_action();assert.equal(calls.length,2);
  dialog.hide();reply.state='Expired';await open();
  assert.equal(calls.length,3);assert(elements.some(e=>e.content==='Previous approval code expired'));
  assert.equal(calls.filter(c=>c.method.endsWith('resend_authorization')).length,0);
  reply={...reply,state:'Pending',expires:2200,generation:2,approver_name:'Updated Owner'};
  const first=resend().events.click();const second=resend().events.click();await Promise.all([first,second]);
  assert.equal(calls.filter(c=>c.method.endsWith('resend_authorization')).length,1);
  assert(resend().content.endsWith('(10:00)'));assert(!input().props.disabled);
  assert(elements.some(e=>e.content==='Approval code shared with: Updated Owner'));
  input().val('654321');reply={...reply,state:'Consumed'};await dialog.options.primary_action();
  const verification=calls.find(c=>c.method.endsWith('verify_and_execute'));
  assert.equal(verification.args.password,'654321');assert.equal(input().val(),'');assert(!frm.__owner_approval_open);
  console.log('PASS: dynamic approver above status, native footer alignment, dialog title/privacy, digits-only input, stable server countdown, expiry, explicit/double resend, masked POST and cleanup');
})().catch(e=>{console.error(e);process.exitCode=1;});
