# WhatsApp message templates

Outside WhatsApp's 24-hour customer-service window a business may send only templates
that Meta has approved. Kural keeps their text here, Tamil first, so what is submitted
for approval is reviewed in git like any other user-facing string.

Rules for every template:

* no personal data beyond what the parameters below allow, never a full value, never a
  secret, never a bearer link (a link may only open the Kural app, which needs sign-in);
* the user's safe word (Phase 6) is a parameter of every reminder template;
* `approval_status` is updated by hand when Meta approves a template. Until then, sends
  outside the window fail and the user hears the update the next time they write.

| Template | Used by |
|---|---|
| `kural_update_ready` | a reply that is due after the window closed (no content) |
| `kural_reminder`, `kural_reminder_digest` | a reminder or the weekly digest outside the window (`kural/reminders/deliver.py`); safe word, what and date only |
| `kural_pin_locked` | the user's helper, when the phone PIN locks (`kural/conversation/phone_pin.py`) |
| `kural_helper_code`, `kural_helper_paired`, `kural_approval_request`, `kural_secret_request`, `kural_helper_removed` | guardian notices (`kural/guardian/notify.py`, v1) |
