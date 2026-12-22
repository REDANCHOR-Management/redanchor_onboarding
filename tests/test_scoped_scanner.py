import base64, datetime, hashlib, importlib.util, pathlib, sys, types, unittest
from unittest.mock import Mock
ROOT=pathlib.Path(__file__).resolve().parents[1]/"redanchor_onboarding"
class Refused(Exception):pass
class Doc(dict):
 def __getattr__(self,k):return self.get(k)
 def __setattr__(self,k,v):self[k]=v
 def db_set(self,values,value=None):
  self.update(values if isinstance(values,dict) else {values:value})
  self.modified=str(self.modified)+"x"
class ScopedScanner(unittest.TestCase):
 def setUp(self):
  f=types.ModuleType("frappe"); f.whitelist=lambda **kw:lambda fn:fn
  f.PermissionError=Refused;f.throw=Mock(side_effect=Refused)
  f.conf={"redanchor_scan_enabled":True,"redanchor_scan_worker":"onboarding-scan-worker@redanchor.in"}
  f.session=types.SimpleNamespace(user=f.conf["redanchor_scan_worker"])
  f.get_roles=Mock(return_value=["Onboarding Scan Worker","All"])
  f.local=types.SimpleNamespace(response={})
  sys.modules["frappe"]=f
  package=types.ModuleType("scoped");package.__path__=[str(ROOT)]
  sys.modules["scoped"]=package
  spec=importlib.util.spec_from_file_location("scoped.upload_trigger",ROOT/"upload_trigger.py")
  self.s=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.s)
  self.f=f;self.raw=bytes.fromhex("89504e470d0a1a0a")+b"FICTIONAL NON GOVERNMENT"
  self.digest=hashlib.sha256(self.raw).hexdigest()
  f.conf["redanchor_scan_approved_digests"]=[self.digest]
  self.d=Doc(name="FICTIONAL",docstatus=0,created_employee=None,modified="2026-12-20 14:00:00",
   custom_scan_status="Queued",custom_scan_file="FILE-FICTIONAL",custom_scan_digest=self.digest)
  self.d.check_permission=Mock(side_effect=AssertionError("worker must not require generic write"))
  self.file=Doc(name="FILE-FICTIONAL",attached_to_doctype="Employee Intake Form",attached_to_field="custom_scan_copy",
   attached_to_name="FICTIONAL",is_private=1,file_size=len(self.raw),file_url="/private/files/fictional.png",
   get_content=Mock(return_value=self.raw))
  f.get_doc=Mock(side_effect=lambda doctype,name,**kw:self.d if doctype=="Employee Intake Form" else self.file)
  f.get_all=Mock(return_value=[self.d])
 def claim(self):return self.s.claim_scan()
 def read(self):
  return self.s.read_approved_scan(self.d.name,self.digest,str(self.d.modified))
 def test_claim_copy_read_finish(self):
  result=self.claim();self.assertEqual(set(result),{"name","sha256","modified"})
  self.assertEqual(self.d.custom_scan_status,"Scanning");self.assertIsNone(self.claim())
  result=self.read();self.assertEqual(set(result),{"mime_type","sha256","data"})
  self.assertEqual(base64.b64decode(result["data"]),self.raw)
  self.assertEqual(result["sha256"],self.digest)
  self.assertEqual(result["mime_type"],"image/png")
  self.assertEqual(self.f.local.response,{})
  readings=[{"readable":True,"first_name":"Mira","middle_name":None,"last_name":"Fictional","date_of_birth":None}]*2
  self.assertTrue(self.s.finish_scan(self.d.name,self.digest,str(self.d.modified),"Review required",readings)["saved"])
  self.assertEqual(self.d.custom_scan_status,"Suggestions ready")
  self.assertNotIn("date_of_birth",self.d.custom_scan_suggestions)
  self.d.check_permission.assert_not_called()
 def test_json_read_keeps_review_claim_open(self):
  self.claim();stamp=self.d.modified
  first=self.read();second=self.read()
  self.assertEqual(first,second)
  self.assertEqual(self.d.modified,stamp)
  self.assertEqual(self.d.custom_scan_status,"Scanning")
  self.assertFalse(self.d.get("custom_scan_suggestions"))
  self.assertEqual(self.f.local.response,{})
 def test_wrong_identity(self):
  self.f.session.user="info@redanchor.in"
  with self.assertRaises(Refused):self.claim()
  self.f.get_doc.assert_not_called()
 def test_broad_config_refused(self):
  self.f.session.user="info@redanchor.in";self.f.conf["redanchor_scan_worker"]="info@redanchor.in"
  with self.assertRaises(Refused):self.claim()
 def test_role_required(self):
  self.f.get_roles.return_value=["All"]
  with self.assertRaises(Refused):self.claim()
 def test_disabled_scan(self):
  self.f.conf["redanchor_scan_enabled"]=False
  with self.assertRaises(Refused):self.claim()
 def test_original_field_refused(self):
  self.file.attached_to_field="aadhaar_card"
  self.assertIsNone(self.claim());self.assertEqual(self.d.custom_scan_status,"Scan unavailable")
  self.file.get_content.assert_not_called()
 def test_public_file_refused(self):
  self.file.is_private=0
  self.assertIsNone(self.claim());self.file.get_content.assert_not_called()
 def test_wrong_doctype_refused(self):
  self.file.attached_to_doctype="Employee"
  self.assertIsNone(self.claim());self.file.get_content.assert_not_called()
 def test_unapproved_digest_refused(self):
  self.f.conf["redanchor_scan_approved_digests"]=[]
  self.assertIsNone(self.claim())
 def test_other_record_file_refused(self):
  self.file.attached_to_name="UNRELATED"
  self.assertIsNone(self.claim())
 def test_bytes_changed_after_claim(self):
  self.claim();self.file.get_content.return_value=self.raw+b"x"
  with self.assertRaises(Refused):self.read()
  self.assertEqual(self.f.local.response,{})
 def test_read_requires_claim(self):
  with self.assertRaises(Refused):self.read()
  self.file.get_content.assert_not_called()
 def test_linked_intake_refused(self):
  self.d.created_employee="MOCK-EMP"
  self.assertIsNone(self.claim())
  with self.assertRaises(Refused):self.read()
 def test_stale_read_refused(self):
  self.claim()
  with self.assertRaises(Refused):self.s.read_approved_scan(self.d.name,self.digest,"stale")
 def test_stale_finish_needs_review(self):
  self.claim()
  self.assertFalse(self.s.finish_scan(self.d.name,self.digest,"stale","Suggestions ready")["saved"])
  self.assertEqual(self.d.custom_scan_status,"Review required")
 def test_repeat_finish_refused(self):
  self.claim();stamp=str(self.d.modified)
  self.s.finish_scan(self.d.name,self.digest,stamp,"Scan unavailable")
  self.assertFalse(self.s.finish_scan(self.d.name,self.digest,stamp,"Scan unavailable")["saved"])
 def test_bad_identifier_refused_before_lookup(self):
  with self.assertRaises(Refused):self.s.read_approved_scan("x"*141,self.digest,str(self.d.modified))
  self.f.get_doc.assert_not_called()
if __name__=="__main__":unittest.main(verbosity=2)
