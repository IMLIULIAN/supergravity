<!-- supergravity:begin -->
## Supergravity Web Subscription Guardrails

1. **Colab Compute Hygiene**: Colab Pro+ keeps runtimes alive in the background for up to 24h even after closing tabs. Unless the user explicitly asks to keep a runtime running, always call `colab_disconnect_all` (or `supergravity colab disconnect-all`) after Colab tasks and verify `active_count_after == 0`.
2. **Dry-Run Before Spending Credits**: Tools that consume web subscription credits (`flow_generate_video`, `flow_generate_image`, `flowmusic_generate`, `whisk_generate_image`, `whisk_animate`, `gemini_deep_research`) default to `submit=False`. Only pass `submit=True` when the user clearly intends to generate/run now.
3. **Auth & Anti-Bot Boundary**: If any tool returns `auth_required`, `onboarding_required`, or `captcha_blocked`, stop immediately and ask the user to run `supergravity login` manually. Never attempt to bypass CAPTCHAs, 2FA, or login walls.
<!-- supergravity:end -->
