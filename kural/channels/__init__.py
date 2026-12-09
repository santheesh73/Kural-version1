"""Channels (v2): how a person reaches Kural — the PWA, WhatsApp, a phone call.

A channel only translates input and output. It never decides anything: planning,
confirmation, tokens and secrets all go through ``kural.conversation`` so that every v1
guarantee holds on every channel. A channel never mints tokens, never drives a browser
and never calls the planner directly (import-linter contract in ``pyproject.toml``).
"""
