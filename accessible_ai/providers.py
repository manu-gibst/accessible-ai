"""Which AI answers the next request: automatic Codex/Claude fallback, or one pinned provider."""

CHOICES = ("auto", "codex", "claude", "openrouter")
HOSTED_CHOICES = ("openrouter",)  # The server has no Codex or Claude Code CLI.
LABELS = {
    "auto": "Automatic (Codex, then Claude Code)",
    "codex": "Codex",
    "claude": "Claude Code",
}


class ProviderSelector:
    """Routes requests to the selected provider. A pinned provider never falls back.

    `answers` is a CodexAnswer, `claude_chat` a ClaudeChat or None, and `apis` maps "openrouter"
    to an OpenAIAnswer (the OpenRouter client). `availability` maps a provider id to a reason it
    cannot be used, or "" when it can. `choices` are the provider ids offered (all by default;
    HOSTED_CHOICES on the server) and `default` is the one selected at start; it must be offered.
    """

    def __init__(self, answers, claude_chat, apis, availability=None, choices=CHOICES,
                 default="auto"):
        if default not in choices:
            raise ValueError("The default provider must be one of the offered choices.")
        self.answers, self.claude_chat, self.apis = answers, claude_chat, dict(apis)
        self.availability = availability or (lambda: {})
        self.choices = tuple(choices)
        self.selected = default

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
        def label(name):  # An API provider is labelled with the model it is set to use.
            return f"{self.apis[name].name} ({self.apis[name].model})" if name in self.apis else LABELS[name]

        providers = [{"id": name, "label": label(name), "available": name not in reasons,
                      "reason": reasons.get(name, "")} for name in self.choices]
        return {"type": "provider_config", "selected": self.selected, "providers": providers}

    def select(self, choice):
        if choice not in self.choices:
            raise ValueError("Unknown AI provider.")
        reason = self.unavailable().get(choice)
        if reason:
            raise ValueError(reason)
        self.selected = choice
        return self.status()

    async def generate(self, image, prompt, knowledge=None):
        answers, choice = self.answers, self.selected
        if choice in self.apis:
            ask = self.apis[choice].ask
        elif choice == "codex":
            ask = lambda picture, text: answers.codex.ask(picture, text, answers.model)
        elif choice == "claude":
            ask = answers.claude.ask
        else:
            ask = None  # auto: Codex, then Claude Code
        ask_images = self.apis[choice].ask_images if choice in self.apis else None
        return await answers.generate(image, prompt, knowledge, ask=ask, ask_images=ask_images)

    def chat_provider(self):
        """Backend for gallery chats, or None when the choice has no chat support (Codex)."""
        if self.selected in self.apis:
            return self.apis[self.selected]
        if self.selected == "codex":
            return None
        return self.claude_chat
