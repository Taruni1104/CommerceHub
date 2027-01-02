"""CommerceHub's narrowly scoped, signed transactional mail endpoint."""
import base64
import binascii
import hashlib
import json
import os
import re
import smtplib
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

MAX_PDF = 2 * 1024 * 1024
MAX_BODY = ((MAX_PDF + 2) // 3) * 4 + 4096
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9.-]{0,189}[A-Za-z0-9])?\.[A-Za-z]{2,63}\Z")
RESET_FRAGMENT = re.compile(r"uid=[A-Za-z0-9_-]{1,96}&token=[a-z0-9]{1,20}-[a-f0-9]{32}\Z")

class RequestError(Exception):
    def __init__(self, code): self.code = code

def b64decode(value, limit):
    if not isinstance(value,str) or len(value)>((limit+2)//3)*4: raise ValueError
    raw=base64.b64decode(value,validate=True)
    if len(raw)>limit or base64.b64encode(raw).decode('ascii')!=value: raise ValueError
    return raw

def strict_object(pairs):
    result={}
    for k,v in pairs:
        if k in result: raise ValueError('duplicate key')
        result[k]=v
    return result

def valid_email(value):
    return isinstance(value,str) and len(value)<=254 and EMAIL.fullmatch(value) and '..' not in value and not value.startswith('.') and '.@' not in value

def verify(raw, signature, public_key, origin, test_recipient=None, now=None):
    if len(raw)>MAX_BODY: raise RequestError(413)
    try:
        sig=b64decode(signature,64)
        if len(sig)!=64: raise ValueError
        Ed25519PublicKey.from_public_bytes(b64decode(public_key,32)).verify(sig,raw)
    except (ValueError,InvalidSignature,TypeError,binascii.Error): raise RequestError(401) from None
    try:
        data=json.loads(raw.decode('utf-8'),object_pairs_hook=strict_object,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        if type(data) is not dict or set(data)!={'template','recipient','issuedAt','requestId','data'}: raise ValueError
        issued=data['issuedAt']; now=time.time() if now is None else now
        if type(issued) is not int or not now-120<=issued<=now+15: raise ValueError
        rid=data['requestId']; u=uuid.UUID(rid)
        if str(u)!=rid or u.version!=4: raise ValueError
        recipient=data['recipient']
        if not valid_email(recipient): raise ValueError
        # Only confirmed test-mode receipts may address registered customers.
        # Password-reset delivery remains explicitly restricted to the test mailbox.
        if data['template']=='password_reset' and (not test_recipient or recipient.casefold()!=test_recipient.casefold()): raise ValueError
        payload=data['data']
        if type(payload) is not dict: raise ValueError
        if data['template']=='password_reset':
            if set(payload)!={'resetUrl'}: raise ValueError
            url=payload['resetUrl']; parsed=urllib.parse.urlsplit(url); allowed=urllib.parse.urlsplit(origin)
            if (not isinstance(url,str) or len(url)>512 or allowed.scheme!='https' or not allowed.netloc or allowed.path not in ('','/') or allowed.query or allowed.fragment or allowed.username or allowed.password or parsed.scheme!=allowed.scheme or parsed.netloc!=allowed.netloc or parsed.path!='/' or parsed.query or not RESET_FRAGMENT.fullmatch(parsed.fragment) or url!=origin.rstrip('/')+'/#'+parsed.fragment): raise ValueError
            pdf=None
        elif data['template']=='invoice_receipt':
            if set(payload)!={'invoiceNumber','orderRef','paymentMode','pdfBase64'} or payload['paymentMode']!='test': raise ValueError
            if not re.fullmatch(r'INV-[0-9]{10,18}',payload['invoiceNumber']) or not re.fullmatch(r'CH-[0-9]{6,18}',payload['orderRef']): raise ValueError
            pdf=b64decode(payload['pdfBase64'],MAX_PDF)
            if not re.match(br'%PDF-1\.[0-7]\r?\n',pdf) or not pdf.rstrip().endswith(b'%%EOF'): raise ValueError
        else: raise ValueError
        return data,pdf
    except (ValueError,TypeError,AttributeError,KeyError,binascii.Error,RecursionError): raise RequestError(422) from None

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def claim(request_id,digest):
    url=os.environ['COMMERCEHUB_CLAIM_URL']; parsed=urllib.parse.urlsplit(url)
    if parsed.scheme!='https' or not parsed.netloc or parsed.username or parsed.password or parsed.path!='/internal/mail-relay/claim/' or parsed.query or parsed.fragment: raise RequestError(503)
    token=os.environ['RELAY_CLAIM_TOKEN']
    if len(token)<32 or not re.fullmatch(r'[A-Za-z0-9_-]+',token): raise RequestError(503)
    body=json.dumps({'requestId':request_id,'bodySha256':digest},separators=(',',':')).encode()
    request=urllib.request.Request(url,data=body,headers={'Content-Type':'application/json','Authorization':'Bearer '+token},method='POST')
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=8) as response:
            if response.status!=204: raise RequestError(503)
    except urllib.error.HTTPError as error:
        raise RequestError(409 if error.code==409 else 503) from None
    except (OSError,ValueError): raise RequestError(503) from None

def construct_message(data,pdf,sender):
    if not valid_email(sender): raise ValueError
    message=EmailMessage();message['From']=sender;message['To']=data['recipient']
    message['Message-ID']=f"<commercehub-{data['requestId']}@commercehub.invalid>"
    payload=data['data']
    if data['template']=='password_reset':
        message['Subject']='Reset your CommerceHub password'
        message.set_content('You requested a CommerceHub password reset.\n\nOpen this link to choose a new password:\n'+payload['resetUrl']+'\n\nIf you did not request this reset, ignore this email.')
    else:
        message['Subject']='CommerceHub test-mode receipt '+payload['invoiceNumber']
        message.set_content('Your CommerceHub test-mode order '+payload['orderRef']+' has been confirmed. Your payment receipt is attached. No real funds were charged.')
        message.add_attachment(pdf,maintype='application',subtype='pdf',filename=payload['invoiceNumber']+'.pdf')
    return message

def send(data,pdf):
    sender=os.environ['SMTP_USERNAME'];password=os.environ['SMTP_PASSWORD']
    if not password: raise ValueError
    message=construct_message(data,pdf,sender)
    with smtplib.SMTP_SSL('smtp.gmail.com',465,timeout=12,context=ssl.create_default_context()) as client:
        client.login(sender,password)
        if client.send_message(message): raise RuntimeError('recipient refused')

def process(raw, signature):
    try:
        data,pdf=verify(raw,signature,os.environ['COMMERCEHUB_RELAY_PUBLIC_KEY'],os.environ['EMAIL_PUBLIC_ORIGIN'],os.getenv('COMMERCEHUB_TEST_RECIPIENT') or None)
        claim(data['requestId'],hashlib.sha256(raw).hexdigest())
    except RequestError as error: return error.code, {'status':'rejected' if error.code<500 else 'unavailable'}
    except Exception: return 503,{'status':'unavailable'}
    try:
        send(data,pdf)
        return 200,{'status':'accepted'}
    except Exception:
        # Do not log SMTP messages, recipients, credentials, reset tokens or attachments.
        return 502,{'status':'unknown'}

class handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def reply(self,code,payload):
        body=json.dumps(payload,separators=(',',':')).encode();self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def do_POST(self):
        if self.path!='/api/commercehub-mail': return self.reply(404,{'status':'rejected'})
        if self.headers.get('Content-Type','').split(';')[0].strip().lower()!='application/json': return self.reply(400,{'status':'rejected'})
        try: length=int(self.headers.get('Content-Length',''))
        except ValueError: return self.reply(400,{'status':'rejected'})
        if length<=0: return self.reply(400,{'status':'rejected'})
        if length>MAX_BODY: return self.reply(413,{'status':'rejected'})
        raw=self.rfile.read(length)
        if len(raw)!=length: return self.reply(400,{'status':'rejected'})
        code,payload=process(raw,self.headers.get('X-CommerceHub-Signature',''));self.reply(code,payload)
    def do_GET(self): self.reply(405,{'status':'rejected'})
