"""WhatsApp Cloud API channel (v2 Phase 3): webhook parsing, media, outbound messages.

Only input/output lives here. The webhook route (``kural.api.routers.whatsapp``) checks
the signature, and ``kural.conversation.inbound`` decides what each message means.
"""
