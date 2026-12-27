# Missed-call text-back

Python 3.9+. No packages needed.

Routing: each entry in `routes` is one business line with its own message and hours.
Quo lines are keyed by phone number ID (`PN...`). Twilio lines are keyed by the number (`+1...`).
`days` uses 0 for Monday.

## Setup
1. `cp config.example.json config.json`, then edit it.
2. Host it somewhere with a public HTTPS address and set `public_url` to it.
3. Set secrets as environment variables. Never commit them.
4. `python3 server.py`

## Quo
- Variables: `QUO_API_KEY`, `QUO_WEBHOOK_KEY` (the `whsec_...` key).
- Create the webhook through the API (header `Quo-Api-Version: 2026-03-30`) for `call.completed`,
  URL `https://your-host/quo`. Webhooks made the old way are signed differently and will be rejected.

## Twilio
- Variables: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`.
- Set the number's "A call comes in" webhook to `https://your-host/twilio/voice` (HTTP POST).
- If the forwarding phone's voicemail picks up, Twilio counts it as answered. Keep
  `ring_seconds` shorter than the voicemail delay.

## Test
`python3 -m unittest`

The tests use fake senders. Make a real test call before relying on it.
