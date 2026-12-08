"""Which AI answers the next request: automatic Codex/Claude fallback, or one pinned provider."""

CHOICES = ("auto", "codex", "claude", "openai")
LABELS = {
    "auto": "Automatic (Codex, then Claude Code)",
    "codex": "Codex",
    "claude": "Claude Code",
    "openai": "OpenAI API",
}


class ProviderSelector:
    """Routes requests to the selected provider. A pinned provider never falls back.

    `answers` is a CodexAnswer, `claude_chat` a ClaudeChat or None, `openai` an OpenAIAnswer.
    `availability` maps a provider id to a reason it cannot be used, or "" when it can.
    """

    def __init__(self, answers, claude_chat, openai, availability=None):
        self.answers, self.claude_chat, self.openai = answers, claude_chat, openai
        self.availability = availability or (lambda: {})
        self.selected = "auto"

    def unavailable(self):
        reasons = dict(self.availability())
        if not self.openai.available:
            reasons.setdefault("openai", "Set 852_OPENAI_KEY on the PC to use OpenAI.")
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
            "openai": self.openai.ask,
        }[choice]
        return await answers.generate(image, prompt, knowledge, ask=ask)

    def chat_provider(self):
        """Backend for gallery chats, or None when the choice has no chat support (Codex)."""
        if self.selected == "openai":
            return self.openai
        if self.selected == "codex":
            return None
        return self.claude_chat
