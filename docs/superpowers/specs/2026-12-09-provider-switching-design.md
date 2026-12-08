# Switching AI providers (OpenRouter)

## Goal
Let the user pick, live from the ClearLens settings page, which AI answers the next request:
`auto` (default), `codex`, `claude` (Claude Code) or `openrouter` (any OpenRouter model that accepts
images, `qwen/qwen4-max` by default; `openai/gpt-6.1-sol` was refused with HTTP 403 for the owner's account).
The picker labels the choice with the configured model. A direct OpenAI API provider was built first and then removed:
OpenAI's API is reached only through OpenRouter.

## Behavior
- `auto` keeps today's flow: Codex first, Claude Code fallback on any non-timeout failure.
- A pinned provider is the only one used. Its failure is shown as an error; there is no fallback.
- The choice lives in memory and resets to `auto` on restart.
- Unavailable providers are listed with a reason and cannot be selected: Codex or Claude Code not on PATH,
  `OPENROUTER_API_KEY` not set.
- Choosing `openrouter` sends the photo to OpenRouter and on to the model's maker. The picker and README say so.

## Components
- `accessible_ai/openai_api.py`: `OpenAIAnswer`, an OpenAI-compatible chat client used for OpenRouter
  (`OpenAIAnswer.openrouter()`). Calls `/chat/completions` with base64 data-URI images and `max_tokens`
  8192, because OpenRouter otherwise holds back credit for the model's whole output limit.
  Key from `OPENROUTER_API_KEY`; model from `--openrouter-model` / `OPENROUTER_MODEL`.
  Same chat interface as `ClaudeChat` (`ask`, `answer`, `start_session`, `remove`); a chat is one stateless
  request holding all photos. Nothing is written to disk. The key never appears in logs or errors.
- `accessible_ai/providers.py`: `ProviderSelector`. Holds selection and availability, routes single-photo
  `generate(image, prompt, knowledge)` and picks the chat backend for gallery chats.
- `pipeline.CodexAnswer.generate` takes an optional `ask` callable so every provider shares one prompt builder.
- `server.py`: `provider_config` / `provider_set` WebSocket messages (viewer only), mirroring the WhatsApp
  settings flow. A change is broadcast to all viewers. Several photos in one chat need Claude Code or OpenRouter.
- `web-ui`: provider picker in `SettingsView`, state in `lib/backend.ts`; rebuilt export committed.

## Tests
Unit: request shape, error mapping, key redaction, timeout, selector routing (auto fallback vs pinned no
fallback), server messages. `tsc --noEmit`, `tests/e2e_browser.py` (demo). No live model calls.
