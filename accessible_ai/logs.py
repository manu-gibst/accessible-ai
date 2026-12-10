"""Timestamped logging, with one line per failed WebSocket handshake instead of a traceback."""

import logging

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class OneLineHandshakeErrors(logging.Filter):
    """websockets logs every dropped handshake with a full traceback. Keep only the cause."""

    def filter(self, record):
        if record.exc_info and record.getMessage() == "opening handshake failed":
            error = record.exc_info[1]
            cause = error.__cause__ or error
            record.msg = "opening handshake failed: %s: %s"
            record.args = (type(cause).__name__, cause)
            record.exc_info = None
            record.exc_text = None
        return True


def configure_logging():
    """WARNING for libraries, INFO for this app's connection log, timestamps on every line."""
    logging.basicConfig(level=logging.WARNING, format=FORMAT, force=True)
    logging.getLogger("accessible_ai").setLevel(logging.INFO)
    for handler in logging.getLogger().handlers:
        handler.addFilter(OneLineHandshakeErrors())
