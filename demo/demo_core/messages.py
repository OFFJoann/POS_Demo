"""Almacenamiento de mensajes flash en la memoria del estado del visitante."""
from django.contrib.messages.storage.base import BaseStorage


class DemoMessageStorage(BaseStorage):
    def __init__(self, request, state, *args, **kwargs):
        self.state = state
        super().__init__(request, *args, **kwargs)

    def _get(self, *args, **kwargs):
        with self.state.lock:
            messages = list(self.state.messages)
            self.state.messages.clear()
        return messages, True

    def _store(self, messages, response, *args, **kwargs):
        with self.state.lock:
            self.state.messages.extend(messages)
            if len(self.state.messages) > 60:
                self.state.messages = self.state.messages[-60:]
        return []
