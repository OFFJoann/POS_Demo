"""
Backend de correo simulado: guarda los mensajes en la lista en memoria RAM del
estado del visitante actual. Nunca abre conexiones SMTP ni de red.
"""
from django.core.mail.backends.base import BaseEmailBackend
from django.utils import timezone

from demo_core.runtime import get_current_state


class DemoEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        state = get_current_state()
        if state is None:
            return 0
        sent = 0
        with state.lock:
            for msg in email_messages:
                attachments = []
                for att in (getattr(msg, 'attachments', None) or []):
                    if isinstance(att, tuple):
                        attachments.append(str(att[0]))
                    else:
                        attachments.append(str(getattr(att, 'filename', att)))
                alternatives = []
                for alt in (getattr(msg, 'alternatives', None) or []):
                    if isinstance(alt, tuple) and len(alt) >= 2:
                        alternatives.append({'content': alt[0], 'mimetype': alt[1]})
                state.outbox.append({
                    'subject': msg.subject,
                    'from': msg.from_email,
                    'to': list(getattr(msg, 'to', []) or []),
                    'cc': list(getattr(msg, 'cc', []) or []),
                    'bcc': list(getattr(msg, 'bcc', []) or []),
                    'body': msg.body,
                    'attachments': attachments,
                    'alternatives': alternatives,
                    'created_at': timezone.now(),
                })
                sent += 1
            if len(state.outbox) > 200:
                state.outbox = state.outbox[-200:]
        return sent
