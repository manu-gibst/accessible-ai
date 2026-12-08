"""Which AI answers the next request: automatic Codex/Claude fallback, or one pinned provider."""

CHOICES = ("auto", "codex", "claude", "openai", "openrouter")
LABELS = {
    "auto": "Automatic (Codex, then Claude Code)",
    "codex": "Codex",
    "claude": "Claude Code",
    "openai": "OpenAI API",
    "openrouter": "GPT 6.1 Sol (OpenRouter)",
}


class ProviderSelector:
    """Routes requests to the selected provider. A pinned provider never falls back.

    `answers` is a CodexAnswer, `claude_chat` a ClaudeChat or None, and `apis` maps "openai" and
    "openrouter" to OpenAIAnswer objects. `availability` maps a provider id to a reason it
    cannot be used, or "" when it can.
    """

    def __init__(self, answers, claude_chat, apis, availability=None):
        self.answers, self.claude_chat, self.apis = answers, claude_chat, dict(apis)
        self.availability = availability or (lambda: {})
        self.selected = "auto"

    def unavailable(self):
        reasons = dict(self.availability())
        for name, api in self.apis.items():
            if not api.available:
                reasons.setdefault(name, f"Set {api.key_variable} on the PC to use {api.name}.")
        if self.claude_chat is None:
            reasons.setdefault("claude", "Claude Code was not found on the PC.")
        return reasons

    def status(self):
        reasons = self.unavailable()
        providers = [{"id": name, "label": LABELS[name], "available": name not in reasons,
                      "reason": reasons.get(name, "")} for name in CHOICES]
        return {"type": "provider_config", "selected": self.selected, "providers": providers}

    def select(self, choice):
        if choice not in CHOICES:
            raise ValueError("Unknown AI provider.")
        reason = self.unavailable().get(choice)
        if reason:
            raise ValueError(reason)
        self.selected = choice
        return self.status()

    async def generate(self, image, prompt, knowledge=None):
        answers, choice = self.answers, self.selected
        ask = {
            "auto": None,
            "codex": lambda picture, text: answers.codex.ask(picture, text, answers.model),
            "claude": answers.claude.ask,
            **{name: api.ask for name, api in self.apis.items()},
        }[choice]
        return await answers.generate(image, prompt, knowledge, ask=ask)

    def chat_provider(self):
        """Backend for gallery chats, or None when the choice has no chat support (Codex)."""
        if self.selected in self.apis:
            return self.apis[self.selected]
        if self.selected == "codex":
            return None
        return self.claude_chat
