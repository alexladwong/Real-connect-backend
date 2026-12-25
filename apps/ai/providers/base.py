"""Provider abstraction for the AI matchmaker.

Business logic never talks to a vendor SDK directly — it calls
``configured_provider.chat`` / ``generate_json``, which route through
``integrations.ai_provider`` (Anthropic / Gemini / Neon AI Gateway with
ordered fallbacks), record an ``AIUsageEvent`` for cost monitoring, and apply
the shared timeout/retry behaviour.
"""
