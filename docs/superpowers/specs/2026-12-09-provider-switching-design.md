# Switching AI providers (OpenAI API added)

## Goal
Let the user pick, live from the ClearLens settings page, which AI answers the next request:
`auto` (default), `codex`, `claude` (Claude Code) or `openai` (OpenAI API).

## Behavior
- `auto` keeps today's flow: Codex first, Claude Code fallback on any non-timeout failure.
- A pinned provider is the only one used. Its failure is shown as an error; there is no fallback.
- The choice lives in memory and resets to `auto` on restart.
- Unavailable providers are listed with a reason and cannot be selected: Codex or Claude Code not on PATH,
  `OPENAI_API_KEY` not set.
- Choosing `openai` sends the photo to OpenAI's API. The picker and README say so.

## Components
- `accessible_ai/openai_api.py`: `OpenAIAnswer`. Calls `/v1/chat/completions` with base64 data-URI images.
  Key from `OPENAI_API_KEY`; model from `--openai-model` / `OPENAI_MODEL` (default: the Codex model name).
  Same chat interface as `ClaudeChat` (`ask`, `answer`, `start_session`, `remove`); a chat is one stateless
  request holding all photos. Nothing is written to disk. The key never appears in logs or errors.
- `accessible_ai/providers.py`: `ProviderSelector`. Holds selection and availability, routes single-photo
  `generate(image, prompt, knowledge)` and picks the chat backend for gallery chats.
- `pipeline.CodexAnswer.generate` takes an optional `ask` callable so every provider shares one prompt builder.
- `server.py`: `provider_config` / `provider_set` WebSocket messages (viewer only), mirroring the WhatsApp
  settings flow. A change is broadcast to all viewers. Several photos in one chat need Claude Code or OpenAI.
- `web-ui`: provider picker in `SettingsView`, state in `lib/backend.ts`; rebuilt export committed.

## Tests
Unit: request shape, error mapping, key redaction, timeout, selector routing (auto fallback vs pinned no
fallback), server messages. `tsc --noEmit`, `tests/e2e_browser.py` (demo). No live OpenAI calls.
