"""Errors shared by the answer writers (Gemini, Claude)."""


class GeneratorError(Exception):
    """Writing an answer failed; the message is fit to show the person asking."""
