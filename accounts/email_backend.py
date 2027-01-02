"""Optional HTTPS transactional mail backend; no SMTP port needed."""
import json
import base64
from urllib.request import Request, urlopen
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend


class ResendEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages or ():
            if not message.recipients():
                continue
            try:
                if not settings.RESEND_API_KEY:
                    raise RuntimeError("HTTPS transactional email is not configured.")
                payload = {"from": message.from_email, "to": list(message.to),
                           "subject": message.subject, "text": message.body}
                if message.attachments:
                    payload["attachments"] = []
                    for attachment in message.attachments:
                        filename, content, mimetype = attachment
                        if not isinstance(content, bytes):
                            content = content.encode()
                        payload["attachments"].append({"filename": filename,
                            "content": base64.b64encode(content).decode("ascii")})
                extra = {"Authorization": f"Bearer {settings.RESEND_API_KEY}", "Content-Type": "application/json"}
                if message.extra_headers.get("X-CommerceHub-Idempotency-Key"):
                    extra["Idempotency-Key"] = message.extra_headers["X-CommerceHub-Idempotency-Key"]
                request = Request("https://api.resend.com/emails", data=json.dumps(payload).encode(),
                                  headers=extra,
                                  method="POST")
                with urlopen(request, timeout=settings.EMAIL_TIMEOUT) as response:
                    if not json.loads(response.read(16384)).get("id"):
                        raise RuntimeError("Email delivery was not accepted.")
                sent += 1
            except Exception:
                if not self.fail_silently:
                    raise RuntimeError("HTTPS email provider did not accept the message.") from None
        return sent
