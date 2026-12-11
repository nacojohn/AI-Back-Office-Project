"""Errors shared by the answer writers (Gemini, Claude) and the encoders."""


class GeneratorError(Exception):
    """Writing an answer failed; the message is fit to show the person asking."""


class EncoderError(Exception):
    """Embedding failed (an encoder other than Gemini, whose errors are Google API
    errors); the message is fit to show an Admin or the person asking."""
