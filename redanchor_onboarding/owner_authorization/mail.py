"""Pure retained-message redaction, tested without mail transport."""
from email.message import EmailMessage
from email import policy

def redact_mime(raw):
    # Replace all retained MIME headers, not only the human-visible body.
    # Queue metadata separately preserves routing IDs needed for the code-free audit.
    msg = EmailMessage(policy=policy.SMTP)
    msg["Subject"] = "REDACTED | REDANCHOR® Authorization"
    msg.set_content("Authorization secret removed.")
    return msg.as_string()
