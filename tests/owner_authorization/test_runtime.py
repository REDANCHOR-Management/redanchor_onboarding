"""Adapter contract tests with Frappe replaced by an in-memory stub. No ERP imports/network."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
BASE=Path(__file__).resolve().parents[2]/'redanchor_onboarding/owner_authorization'
frappe=types.ModuleType('frappe');frappe.conf={};frappe.session=NS(user='Pranali');frappe.local=NS()
frappe.PermissionError=PermissionError
frappe.throw=lambda message,*args: (_ for _ in ()).throw(PermissionError(message))
frappe.whitelist=lambda **kw:lambda fn:fn
frappe.db=NS()
sys.modules['frappe']=frappe
for name in ['frappe.email','frappe.email.doctype','frappe.email.doctype.email_queue','frappe.email.doctype.email_queue.email_queue','frappe.model','frappe.model.document','frappe.rate_limiter']:
 sys.modules[name]=types.ModuleType(name)
sys.modules['frappe.email.doctype.email_queue.email_queue'].EmailQueue=type('EmailQueue',(),{})
sys.modules['frappe.model.document'].Document=type('Document',(),{})
sys.modules['frappe.rate_limiter'].rate_limit=lambda **kw:lambda fn:fn
pkg=types.ModuleType('owner_auth');pkg.__path__=[str(BASE)];sys.modules['owner_auth']=pkg
for name in ['core','mail','runtime']:
 spec=importlib.util.spec_from_file_location('owner_auth.'+name,BASE/(name+'.py'))
 mod=importlib.util.module_from_spec(spec);sys.modules[spec.name]=mod;spec.loader.exec_module(mod)
r=sys.modules['owner_auth.runtime']

class Doc(dict):
 name='SYNTHETIC-A'
 def get_doc_before_save(self):return {'custom_bank_lock':1,'bank_ac_no':None,'ifsc_code':None}

class RuntimeTests(unittest.TestCase):
 def setUp(self):
  frappe.conf={'owner_otp_enabled':True,'owner_otp_pilot_employee':'SYNTHETIC-A'};frappe.session.user='Pranali';frappe.local=NS()
 def test_disabled_by_default(self):
  with self.assertRaises(PermissionError):r.enabled()
 def test_separate_retention_gate(self):
  frappe.conf['owner_otp_mail_retention_verified']=True;r.enabled()
 def test_raw_save_cannot_unlock(self):
  with self.assertRaises(PermissionError):r.guard_employee(Doc(custom_bank_lock=0))
 def test_client_forged_context_cannot_unlock(self):
  frappe.local.owner_otp_context=('marker','id','SYNTHETIC-A','Pranali')
  with self.assertRaises(PermissionError):r.guard_employee(Doc(custom_bank_lock=0))
 def test_internal_bound_transition_allowed(self):
  frappe.local.owner_otp_context=(r._CONTEXT,'id','SYNTHETIC-A','Pranali')
  r.guard_employee(Doc(custom_bank_lock=0))
 def test_wrong_target_context_denied(self):
  frappe.local.owner_otp_context=(r._CONTEXT,'id','SYNTHETIC-B','Pranali')
  with self.assertRaises(PermissionError):r.guard_employee(Doc(custom_bank_lock=0))
 def test_unlock_cannot_change_bank_value(self):
  frappe.local.owner_otp_context=(r._CONTEXT,'id','SYNTHETIC-A','Pranali')
  with self.assertRaises(PermissionError):r.guard_employee(Doc(custom_bank_lock=0,bank_ac_no='synthetic'))
 def test_unrelated_save_unaffected(self):r.guard_employee(Doc(custom_bank_lock=1))
 def test_owner_only_query(self):self.assertEqual(r.owner_query('Pranali'),'1=0');self.assertEqual(r.owner_query(r.OWNER),'')
 def test_controller_permissions(self):
  self.assertTrue(r.owner_permission(user=r.OWNER,ptype='read'))
  self.assertFalse(r.owner_permission(user='Pranali',ptype='read'))
  self.assertFalse(r.owner_permission(user=r.OWNER,ptype='write'))
 def test_history_denies_changes_and_deletion(self):
  d=NS(is_new=lambda:False)
  with self.assertRaises(PermissionError):r.guard_audit_update(d)
  with self.assertRaises(PermissionError):r.guard_audit_delete(d)
 def test_secret_queue_owner_only(self):
  doc={'reference_doctype':r.REGISTER}
  self.assertFalse(r.queue_permission(doc,user='Pranali',ptype='read'))
  self.assertTrue(r.queue_permission(doc,user=r.OWNER,ptype='read'))
  self.assertTrue(r.queue_permission({'reference_doctype':'Other'},user='Pranali',ptype='read'))
  self.assertTrue(r.queue_query('Pranali'));self.assertEqual(r.queue_query(r.OWNER),'')
 def test_failure_notification_masks_subject_before_insert(self):
  frappe.db.get_value=lambda *args,**kw:r.REGISTER
  class N(dict):
   document_name='synthetic-queue'
  doc=N(document_type='Email Queue',document_name='synthetic-queue');doc.subject='123456 | Subject'
  r.guard_mail_notification(doc);self.assertNotIn('123456',doc.subject)
 def test_redact_queue_updates_full_mime_without_communication(self):
  calls=[]
  frappe.get_doc=lambda *args:NS(reference_doctype=r.REGISTER,message='Subject: 123456\r\n\r\n123456',status='Not Sent')
  frappe.db.set_value=lambda *args,**kwargs:calls.append((args,kwargs))
  r.scrub_queue('synthetic-queue',terminal=True)
  values=calls[0][0][2];self.assertNotIn('123456',values['message']);self.assertEqual(values['status'],'Error');self.assertEqual(values['error'],'')


 def test_nonpilot_raw_save_unchanged(self):
  doc=Doc(custom_bank_lock=0);doc.name='SYNTHETIC-B';r.guard_employee(doc)
 def test_new_audit_row_allowed(self):r.guard_audit_update(NS(is_new=lambda:True))
 def test_native_status_commit_removes_headers_body_and_error(self):
  calls=[]
  base=sys.modules['frappe.email.doctype.email_queue.email_queue'].EmailQueue
  base.update_db=lambda _,**kw:calls.append(kw)
  q=r.AuthorizationEmailQueue();q.reference_doctype=r.REGISTER;q.message='Subject: 123456\r\n\r\n123456'
  q.update_db(status='Sent',error='123456',commit=True)
  self.assertEqual(calls[0]['error'],'');self.assertNotIn('123456',calls[0]['message']);self.assertTrue(calls[0]['commit'])
 def callback(self,status='sent',ref=None):
  calls=[];frappe.get_site_config=lambda:{'sk_email_delivery_service':'synthetic-callback-secret'}
  frappe.db.get_value=lambda *a,**kw:'synthetic-queue'
  frappe.get_doc=lambda *a:NS(reference_doctype=ref or r.REGISTER,message='Subject: 123456\r\n\r\n123456')
  frappe.db.set_value=lambda *a,**kw:calls.append(a)
  frappe.db.commit=lambda:calls.append('commit')
  return calls
 def test_callback_scrubs_same_write_as_delivery(self):
  calls=self.callback()
  r.managed_mail_status(secret_key='synthetic-callback-secret',message_id='synthetic-id',status='sent')
  values=calls[0][2];self.assertEqual(values['status'],'Sent');self.assertNotIn('123456',str(values));self.assertEqual(calls[1],'commit')
 def test_callback_failure_never_persists_delivery_text(self):
  calls=self.callback()
  r.managed_mail_status(secret_key='synthetic-callback-secret',message_id='synthetic-id',status='failed',delivery_message='123456 sensitive')
  values=calls[0][2];self.assertEqual(values['status'],'Error');self.assertEqual(values['error'],'');self.assertNotIn('123456',str(values))
 def test_callback_rejects_invalid_secret_without_db_lookup(self):
  calls=self.callback();frappe.db.get_value=lambda *a,**kw:self.fail('unauthenticated DB access')
  r.managed_mail_status(secret_key='invalid',message_id='synthetic-id',status='sent');self.assertEqual(calls,[])
 def test_unrelated_managed_mail_uses_original_callback(self):
  self.callback(ref='Other');calls=[]
  mod=types.ModuleType('email_delivery_service.controller');mod.update_status=lambda **kw:calls.append(kw)
  sys.modules['email_delivery_service']=types.ModuleType('email_delivery_service');sys.modules[mod.__name__]=mod
  r.managed_mail_status(secret_key='synthetic-callback-secret',message_id='synthetic-id',status='sent')
  self.assertEqual(len(calls),1)
 def mail_setup(self, forced_name=0):
  account=NS(email_id='notifications@synthetic.invalid',get=lambda field:forced_name)
  module=types.ModuleType('frappe.email.doctype.email_account.email_account')
  module.EmailAccount=NS(find_outgoing=lambda **kw:account)
  sys.modules[module.__name__]=module
  calls=[]
  frappe.get_doc=lambda *a:NS(get_formatted_email=lambda context:{'message':'synthetic rendered template'})
  frappe.sendmail=lambda **kw:calls.append(kw) or NS(name='synthetic-queue')
  frappe.enqueue=lambda *a,**kw:None
  store=object.__new__(r.Store);store.actions={r.ACTION:{'label':'Unlock Bank Details'}}
  request=NS(name='SYNTHETIC-REQUEST',requester='Pranali',action=r.ACTION,target='SYNTHETIC-A',effect=r.EFFECT,expires=2000)
  return store,request,calls
 def test_native_per_message_sender_preserves_address_and_retention(self):
  store,request,calls=self.mail_setup();store.queue_mail(request,r.OWNER,'123456')
  self.assertEqual(calls[0]['sender'],'REDANCHOR Systems <notifications@synthetic.invalid>')
  self.assertEqual(calls[0]['recipients'],[r.OWNER]);self.assertTrue(calls[0]['redact_message_after_send'])
  self.assertIsNone(calls[0]['communication']);self.assertEqual(calls[0]['cc'],[]);self.assertEqual(calls[0]['bcc'],[])
 def test_forced_sender_name_stops_without_global_change_or_mail(self):
  store,request,calls=self.mail_setup(forced_name=1)
  with self.assertRaises(RuntimeError):store.queue_mail(request,r.OWNER,'123456')
  self.assertEqual(calls,[])
 def test_client_status_has_server_time(self):
  old_service=r.service;old_stamp=r.stamp
  try:
   r.service=lambda:NS(status=lambda *a:{'state':'Expired','expires':1000})
   r.stamp=lambda:1500
   self.assertEqual(r.get_authorization_status('SYNTHETIC-REQUEST')['server_now'],1500)
  finally:r.service=old_service;r.stamp=old_stamp
 def test_dynamic_approver_name_uses_only_server_fixed_user(self):
  old_service=r.service;queries=[];names=iter(['Synthetic Owner','Updated Owner'])
  try:
   r.service=lambda:NS(status=lambda *a:{'state':'Pending','expires':2000})
   def lookup(*args,**kwargs):queries.append(args);return next(names)
   frappe.db.get_value=lookup
   self.assertEqual(r.get_authorization_status('SYNTHETIC-REQUEST')['approver_name'],'Synthetic Owner')
   self.assertEqual(r.get_authorization_status('SYNTHETIC-REQUEST')['approver_name'],'Updated Owner')
   self.assertEqual(queries,[("User",r.OWNER,"full_name")]*2)
  finally:r.service=old_service
 def test_boot_flags_default_off(self):
  frappe.conf={};boot=NS();r.boot_session(boot)
  self.assertFalse(boot.owner_otp_enabled);self.assertIsNone(boot.owner_otp_pilot_employee)

if __name__=='__main__':unittest.main(verbosity=2)
