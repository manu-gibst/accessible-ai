"""Turn a formatted answer into readable text for desktop typing."""

import re


MATH_SYMBOLS = {
    r"\geq": "≥", r"\ge": "≥", r"\leq": "≤", r"\le": "≤",
    r"\neq": "≠", r"\times": "×", r"\cdot": "·", r"\infty": "∞",
    r"\to": "→", r"\Rightarrow": "⇒", r"\implies": "⇒",
}


def typing_text(markdown):
    """Remove display markup without changing the mathematical argument."""
    text = markdown.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)
    text = re.sub(r"(?m)^\s{0,3}>\s?", "", text)
    text = re.sub(r"(?m)^\s*[-*+]\s+", "• ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"(\*\*|__)(.*?)\1", r"\2", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", text)
    text = re.sub(r"(?<!_)_([^_\n]+)_(?!_)", r"\1", text)
    text = text.replace("```", "").replace("`", "")
    text = text.replace("$$", "").replace("$", "")
    text = text.replace(r"\(", "").replace(r"\)", "")
    text = text.replace(r"\[", "").replace(r"\]", "")
    text = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r"(\1)/(\2)", text)
    text = re.sub(r"\\(?:text|mathrm)\{([^{}]+)\}", r"\1", text)
    text = text.replace(r"\left", "").replace(r"\right", "")
    for command, symbol in MATH_SYMBOLS.items():
        text = text.replace(command, symbol)
    text = re.sub(r"\^\{([^{}]+)\}", r"^(\1)", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
