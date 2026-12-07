import unittest

from accessible_ai.answer_text import typing_text


class TypingTextTests(unittest.TestCase):
    def test_markdown_and_math_become_readable_text(self):
        formatted = (
            "## Proof\n\n1. **Base case:** $2^2=4>3$.\n"
            "2. **Step:** $2^{k+1}>2(k+1)\\geq k+2$.\n\n"
            "$$\\frac{a}{b}\\leq 1$$\n\n"
            "[Source](https://example.com)"
        )
        self.assertEqual(typing_text(formatted), (
            "Proof\n\n1. Base case: 2^2=4>3.\n"
            "2. Step: 2^(k+1)>2(k+1)≥ k+2.\n\n"
            "(a)/(b)≤ 1\n\nSource"
        ))


if __name__ == "__main__":
    unittest.main()
