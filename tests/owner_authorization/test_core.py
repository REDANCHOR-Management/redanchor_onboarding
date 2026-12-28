import copy
import importlib.util
import json
from pathlib import Path
import sys
import threading
import unittest
from contextlib import contextmanager
BASE=Path(__file__).resolve().parents[2]/'redanchor_onboarding/owner_authorization'
def load(name):
 spec=importlib.util.spec_from_file_location(name,BASE/(name+'.py'))
 mod=importlib.util.module_from_spec(spec);sys.modules[name]=mod;spec.loader.exec_module(mod);return mod
core=load('core');mail=load('mail')

class FakeStore:
 def __init__(self):
  self.key=b'isolated synthetic secret';self.rows={};self.events=[];self.mail=[];self.calls=0
  self.targets={'SYNTHETIC-A':{'modified':1,'locked':True},'SYNTHETIC-B':{'modified':1,'locked':True}}
  self.denied=set();self.lock=threading.RLock();self.fail=False
 @contextmanager
 def atomic(self,user,target,target_doctype="Employee"):
  with self.lock:
   old=copy.deepcopy((self.rows,self.events,self.mail,self.targets,self.calls))
   try: yield
   except Exception:
    self.rows,self.events,self.mail,self.targets,self.calls=old;raise
 @contextmanager
 def action_savepoint(self):
  old=copy.deepcopy((self.targets,self.calls))
  try:yield
  except Exception:
   self.targets,self.calls=old;raise
 def snapshot(self,user,target,action=core.ACTION):
  if user in self.denied or not self.targets[target]['locked']:raise PermissionError()
  return copy.deepcopy(self.targets[target])
 def get(self,rid):return copy.deepcopy(self.rows[rid])
 def put(self,r):self.rows[r.name]=copy.deepcopy(r)
 def pending(self,target,target_doctype="Employee"):return [self.get(r.name) for r in self.rows.values() if r.target==target and r.state=='Pending']
 def latest(self,user,target,action,target_doctype="Employee"):
  rows=[r for r in self.rows.values() if r.requester==user and r.target==target and r.action==action]
  return self.get(rows[-1].name) if rows else None
 def append_event(self,e):self.events.append(copy.deepcopy(e))
 def check_request_limit(self,user,now):
  if sum(e['requester']==user and e['event']=='Email queued' and e['at']>now-3600 for e in self.events)>=10:raise PermissionError()
 def queue_mail(self,r,recipient,code):self.mail.append({'request':r.name,'recipient':recipient,'code':code})
 def scrub_mail(self,rid):
  for m in self.mail:
   if m['request']==rid:m['code']='REDACTED'
 def pcr_unlock(self,user,r):
  self.snapshot(user,r.target);self.calls+=1;self.targets[r.target]['locked']=False
  if self.fail:raise RuntimeError('synthetic failure')

class Tests(unittest.TestCase):
 def setUp(self):
  self.s=FakeStore();self.now=1000.;self.n=100000
  def code():self.n+=1;return str(self.n)
  self.v=core.Service(self.s,lambda:self.now,code)
 def request(self,user='Pranali',target='SYNTHETIC-A'):
  return self.v.request(user,core.ACTION,target)
 def code(self):return self.s.mail[-1]['code']
 def test_six_digits_production_generator(self):
  v=core.Service(self.s,lambda:self.now);r=v.request('Pranali',core.ACTION,'SYNTHETIC-A')
  self.assertRegex(self.code(),r'^\d{6}$')
 def test_recipient_fixed(self):
  self.request();self.assertEqual(self.s.mail[-1]['recipient'],'info@redanchor.in')
 def test_no_secret_in_status_rows_or_events(self):
  status=self.request();code=self.code()
  self.assertNotIn(code,json.dumps(status));self.assertNotIn(code,str(self.s.rows));self.assertNotIn(code,str(self.s.events))
  self.assertNotIn('verifier',status)
 def test_two_requesters_independent(self):
  a=self.request();ac=self.code();b=self.request('Preeti','SYNTHETIC-B');bc=self.code()
  self.assertNotEqual(a['name'],b['name'])
  self.assertEqual(self.v.execute('Pranali',a['name'],ac)['state'],'Consumed')
  self.assertEqual(self.v.execute('Preeti',b['name'],bc)['state'],'Consumed');self.assertEqual(self.s.calls,2)
 def test_duplicate_click_no_new_mail(self):
  a=self.request();b=self.request();self.assertEqual(a['name'],b['name']);self.assertEqual(len(self.s.mail),1)
 def test_same_target_other_user_blocked(self):
  self.request()
  with self.assertRaises(PermissionError):self.request('Preeti')
 def test_wrong_requester(self):
  a=self.request();c=self.code()
  with self.assertRaises(PermissionError):self.v.execute('Preeti',a['name'],c)
  self.assertEqual(self.s.calls,0)
 def test_code_bound_to_request(self):
  a=self.request();ac=self.code();b=self.request('Preeti','SYNTHETIC-B')
  self.assertEqual(self.v.execute('Preeti',b['name'],ac)['state'],'Pending');self.assertEqual(self.s.calls,0)
 def test_changed_version_stale(self):
  a=self.request();c=self.code();self.s.targets['SYNTHETIC-A']['modified']=2
  self.assertEqual(self.v.execute('Pranali',a['name'],c)['state'],'Stale');self.assertEqual(self.s.calls,0)
 def test_expiry_at_exact_boundary(self):
  a=self.request();c=self.code();self.now+=6000
  self.assertEqual(self.v.execute('Pranali',a['name'],c)['state'],'Expired');self.assertEqual(self.s.calls,0)
 def test_resend_cooldown(self):
  a=self.request();self.v.resend('Pranali',a['name']);self.assertEqual(len(self.s.mail),1)
 def test_resend_revokes_old_code(self):
  a=self.request();old=self.code();self.now+=600;self.v.resend('Pranali',a['name']);new=self.code()
  self.assertEqual(self.v.execute('Pranali',a['name'],old)['state'],'Pending')
  self.assertEqual(self.v.execute('Pranali',a['name'],new)['state'],'Consumed')
 def test_resend_preserves_attempt_budget(self):
  a=self.request()
  for _ in range(4):self.v.execute('Pranali',a['name'],'wrong')
  self.now+=600;self.v.resend('Pranali',a['name'])
  self.assertEqual(self.v.execute('Pranali',a['name'],'wrong')['state'],'Locked')
 def test_resend_does_not_reuse_same_numeric_code(self):
  a=self.request();old=self.code();self.now+=600
  values=iter([old, '654321']);self.v.code=lambda:next(values)
  self.v.resend('Pranali',a['name']);self.assertEqual(self.code(),'654321')
 def test_resend_cap(self):
  a=self.request()
  for _ in range(4):self.now+=600;self.v.resend('Pranali',a['name'])
  self.assertEqual(len(self.s.mail),4)
 def test_permission_rechecked(self):
  a=self.request();c=self.code();self.s.denied.add('Pranali')
  self.assertEqual(self.v.execute('Pranali',a['name'],c)['state'],'Revoked');self.assertEqual(self.s.calls,0)
 def test_single_use_replay(self):
  a=self.request();c=self.code();self.v.execute('Pranali',a['name'],c)
  self.assertEqual(self.v.execute('Pranali',a['name'],c)['state'],'Consumed');self.assertEqual(self.s.calls,1)
 def test_concurrent_double_execute(self):
  a=self.request();c=self.code();barrier=threading.Barrier(3);results=[]
  def run():barrier.wait();results.append(self.v.execute('Pranali',a['name'],c)['state'])
  threads=[threading.Thread(target=run) for _ in range(2)]
  [t.start() for t in threads];barrier.wait();[t.join() for t in threads]
  self.assertEqual(results,['Consumed','Consumed']);self.assertEqual(self.s.calls,1)
 def test_action_failure_rolls_back_and_revokes(self):
  a=self.request();c=self.code();self.s.fail=True
  self.assertEqual(self.v.execute('Pranali',a['name'],c)['state'],'Failed')
  self.assertTrue(self.s.targets['SYNTHETIC-A']['locked']);self.assertEqual(self.s.calls,0)
  self.assertEqual(self.s.rows[a['name']].verifier,'')
 def test_owner_revoke(self):
  a=self.request();self.assertEqual(self.v.revoke(core.OWNER,a['name'])['state'],'Revoked')
 def test_requester_cannot_revoke(self):
  a=self.request()
  with self.assertRaises(PermissionError):self.v.revoke('Pranali',a['name'])
 def test_arbitrary_action_denied(self):
  with self.assertRaises(PermissionError):self.v.request('Pranali','os.system','SYNTHETIC-A')
 def test_policy_change_revoked(self):
  a=self.request();c=self.code();r=self.s.get(a['name']);r.policy_version=2;self.s.put(r)
  self.assertEqual(self.v.execute('Pranali',a['name'],c)['state'],'Revoked')
 def test_expired_reopen_never_sends_and_preserves_expiry(self):
  a=self.request();self.now+=601;b=self.request()
  self.assertEqual(a['name'],b['name']);self.assertEqual(b['state'],'Expired')
  self.assertEqual(a['expires'],b['expires']);self.assertEqual(len(self.s.mail),1)
 def test_reopen_timer_and_ten_minute_validity(self):
  a=self.request();self.assertEqual(a['expires']-self.now,600)
  self.now+=123;b=self.request();self.assertEqual(a['expires'],b['expires'])
  self.assertEqual(len(self.s.mail),1)
 def test_explicit_resend_after_status_expiry(self):
  a=self.request();old=self.code();self.now+=600;self.v.status('Pranali',a['name'])
  b=self.v.resend('Pranali',a['name']);self.assertEqual(b['generation'],2)
  self.assertEqual(b['expires']-self.now,600);self.assertEqual(len(self.s.mail),2)
  self.assertEqual(self.v.execute('Pranali',a['name'],old)['state'],'Pending')
 def test_double_resend_queues_once(self):
  a=self.request();self.now+=600;self.v.resend('Pranali',a['name']);self.v.resend('Pranali',a['name'])
  self.assertEqual(len(self.s.mail),2)
 def test_expired_resend_rechecks_record_and_permission(self):
  a=self.request();self.now+=600;self.s.targets['SYNTHETIC-A']['modified']=2
  self.assertEqual(self.v.resend('Pranali',a['name'])['state'],'Stale');self.assertEqual(len(self.s.mail),1)
 def test_existing_issued_expiry_not_extended(self):
  a=self.request();r=self.s.get(a['name']);r.expires=r.created+300;self.s.put(r)
  self.now+=300;self.assertEqual(self.request()['state'],'Expired');self.assertEqual(len(self.s.mail),1)
 def test_redaction_removes_subject_body_and_extra_headers(self):
  raw='Subject: 123456 | REDANCHOR Authorization\r\nX-Original-Subject: 123456\r\n\r\nCode 123456'
  out=mail.redact_mime(raw);self.assertNotIn('123456',out);self.assertNotIn('X-Original-Subject',out)
 def test_event_snapshot_has_effect_and_outcome(self):
  a=self.request();c=self.code();self.v.execute('Pranali',a['name'],c)
  e=self.s.events[-1];self.assertEqual(e['event'],'Consumed');self.assertEqual(e['effect'],core.EFFECT);self.assertTrue(e['outcome'])

if __name__=='__main__':unittest.main(verbosity=2)
