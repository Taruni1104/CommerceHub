import base64, hashlib, importlib.util, json, os, time, unittest, uuid
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
spec=importlib.util.spec_from_file_location('relay',Path(__file__).parents[1]/'api/commercehub-mail.py')
relay=importlib.util.module_from_spec(spec);spec.loader.exec_module(relay)

class TestRelay(unittest.TestCase):
 def setUp(self):
  self.key=Ed25519PrivateKey.generate();self.pub=base64.b64encode(self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode();self.now=int(time.time()); self.origin='https://commercehub.example.test';self.recipient='fixture@example.test';self.valid={'template':'password_reset','recipient':self.recipient,'issuedAt':self.now,'requestId':str(uuid.uuid4()),'data':{'resetUrl':self.origin+'/#uid=MQ&token=abc-'+32*'a'}}
 def sign(self,value):
  raw=value if isinstance(value,bytes) else json.dumps(value,separators=(',',':')).encode();return raw,base64.b64encode(self.key.sign(raw)).decode()
 def verify(self,value):return relay.verify(*self.sign(value),self.pub,self.origin,self.recipient,self.now)
 def test_reset(self):
  data,pdf=self.verify(self.valid);self.assertIsNone(pdf);message=relay.construct_message(data,pdf,'sender@example.test');self.assertEqual(message['Subject'],'Reset your CommerceHub password');self.assertIn(self.valid['data']['resetUrl'],message.get_content())
 def test_tamper_and_invalid_schema(self):
  raw,sig=self.sign(self.valid)
  with self.assertRaises(relay.RequestError) as e:relay.verify(raw+b' ',sig,self.pub,self.origin,self.recipient,self.now)
  self.assertEqual(e.exception.code,401)
  mutations=[{'recipient':'other@example.test'},{'recipient':'a@example.test\nBcc:x@example.test'},{'issuedAt':self.now-121},{'issuedAt':self.now+16},{'requestId':'123'},{'subject':'arbitrary'},{'template':'marketing'},{'data':{'resetUrl':'https://evil.example/#uid=MQ&token=abc-'+32*'a'}},{'data':{'resetUrl':self.origin+'/another/#uid=MQ&token=abc-'+32*'a'}},{'data':{'resetUrl':self.origin+'/#uid=MQ&token=abc-'+32*'a'+'&next=evil'}},{'data':{'resetUrl':self.valid['data']['resetUrl'],'body':'arbitrary'}}]
  for change in mutations:
   with self.subTest(change=change),self.assertRaises(relay.RequestError) as e:self.verify({**self.valid,**change})
   self.assertEqual(e.exception.code,422)
  with self.assertRaises(relay.RequestError):self.verify(raw.replace(b'"template":',b'"template":"password_reset","template":',1))
 def test_invoice(self):
  sample=b'%PDF-1.4\nfixture\n%%EOF\n'; payload={'invoiceNumber':'INV-0000000001','orderRef':'CH-000001','paymentMode':'test','pdfBase64':base64.b64encode(sample).decode()}; data,pdf=self.verify({**self.valid,'template':'invoice_receipt','data':payload});self.assertEqual(pdf,sample)
  msg=relay.construct_message(data,pdf,'sender@example.test');part=list(msg.iter_attachments())[0];self.assertEqual(part.get_filename(),'INV-0000000001.pdf');self.assertEqual(part.get_content_type(),'application/pdf');self.assertEqual(part.get_payload(decode=True),sample)
  for field,value in [('paymentMode','live'),('invoiceNumber','../evil'),('pdfBase64',base64.b64encode(b'not PDF').decode()),('pdfBase64','A'*(relay.MAX_BODY+1))]:
   with self.subTest(field=field), self.assertRaises(relay.RequestError):self.verify({**self.valid,'template':'invoice_receipt','data':{**payload,field:value}})
 def test_customer_invoice_scope_and_reset_stays_test_only(self):
  sample=b'%PDF-1.4\nfixture\n%%EOF\n';payload={'invoiceNumber':'INV-0000000002','orderRef':'CH-000002','paymentMode':'test','pdfBase64':base64.b64encode(sample).decode()}
  customer='customer@example.test';invoice={**self.valid,'template':'invoice_receipt','recipient':customer,'data':payload}
  raw,sig=self.sign(invoice);claimed=set()
  def claim(id,digest):
   self.assertEqual(digest,hashlib.sha256(raw).hexdigest())
   if id in claimed:raise relay.RequestError(409)
   claimed.add(id)
  with patch.dict(os.environ,{'COMMERCEHUB_RELAY_PUBLIC_KEY':self.pub,'EMAIL_PUBLIC_ORIGIN':self.origin,'COMMERCEHUB_TEST_RECIPIENT':self.recipient}),patch.object(relay,'claim',side_effect=claim) as claim_call,patch.object(relay,'send') as send:
   self.assertEqual(relay.process(raw,sig),(200,{'status':'accepted'}));self.assertEqual(send.call_args.args[0]['recipient'],customer)
   self.assertEqual(relay.process(raw,sig),(409,{'status':'rejected'}));self.assertEqual(send.call_count,1)
   reset_raw,reset_sig=self.sign({**self.valid,'recipient':customer})
   self.assertEqual(relay.process(reset_raw,reset_sig),(422,{'status':'rejected'}));self.assertEqual(claim_call.call_count,2)
  with self.assertRaises(relay.RequestError):relay.verify(*self.sign(self.valid),self.pub,self.origin,None,self.now)
  for bad in ('invalid','a@example.test\nBcc:x@example.test'):
   with self.assertRaises(relay.RequestError):self.verify({**invoice,'recipient':bad})
 def test_claim_before_send_and_replay(self):
  raw,sig=self.sign(self.valid);claimed=set();order=[]
  def claim(id,digest):
   order.append('claim');self.assertEqual(digest,hashlib.sha256(raw).hexdigest())
   if id in claimed:raise relay.RequestError(409)
   claimed.add(id)
  with patch.dict(os.environ,{'COMMERCEHUB_RELAY_PUBLIC_KEY':self.pub,'EMAIL_PUBLIC_ORIGIN':self.origin,'COMMERCEHUB_TEST_RECIPIENT':self.recipient}),patch.object(relay,'claim',side_effect=claim),patch.object(relay,'send',side_effect=lambda *_:order.append('send')) as send:
   self.assertEqual(relay.process(raw,sig),(200,{'status':'accepted'}));self.assertEqual(relay.process(raw,sig),(409,{'status':'rejected'}));self.assertEqual(send.call_count,1);self.assertEqual(order,['claim','send','claim'])
 def test_claim_failure_and_smtp_unknown(self):
  raw,sig=self.sign(self.valid)
  with patch.dict(os.environ,{'COMMERCEHUB_RELAY_PUBLIC_KEY':self.pub,'EMAIL_PUBLIC_ORIGIN':self.origin,'COMMERCEHUB_TEST_RECIPIENT':self.recipient}),patch.object(relay,'claim',side_effect=relay.RequestError(503)),patch.object(relay,'send') as send:
   self.assertEqual(relay.process(raw,sig),(503,{'status':'unavailable'}));send.assert_not_called()
  with patch.dict(os.environ,{'COMMERCEHUB_RELAY_PUBLIC_KEY':self.pub,'EMAIL_PUBLIC_ORIGIN':self.origin,'COMMERCEHUB_TEST_RECIPIENT':self.recipient}),patch.object(relay,'claim'),patch.object(relay,'send',side_effect=OSError('fixture')):
   self.assertEqual(relay.process(raw,sig),(502,{'status':'unknown'}))
 def test_claim_http_contract(self):
  class Response:
   status=204
   def __enter__(self):return self
   def __exit__(self,*args):pass
  class Opener:
   def open(self,request,timeout):
    self.request=request;self.timeout=timeout;return Response()
  o=Opener();rid=self.valid['requestId'];digest='a'*64
  with patch.dict(os.environ,{'COMMERCEHUB_CLAIM_URL':'https://backend.example.test/internal/mail-relay/claim/','RELAY_CLAIM_TOKEN':'x'*32}),patch.object(relay.urllib.request,'build_opener',return_value=o):
   relay.claim(rid,digest);self.assertEqual(o.request.method,'POST');self.assertEqual(o.request.get_header('Authorization'),'Bearer '+'x'*32);self.assertEqual(json.loads(o.request.data),{'requestId':rid,'bodySha256':digest});self.assertEqual(o.timeout,8)
  self.assertIsNone(relay.NoRedirect().redirect_request(None,None,None,None,None))
if __name__=='__main__':unittest.main()
