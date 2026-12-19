import logging
import sys
import unittest

from accessible_ai.logs import FORMAT, OneLineHandshakeErrors


def record_with(message, exc_info=None):
    return logging.LogRecord("websockets.server", logging.ERROR, __file__, 1, message, (), exc_info)


class LogTests(unittest.TestCase):
    def test_handshake_failure_becomes_one_line_with_its_cause(self):
        try:
            try:
                raise EOFError("stream ends after 0 bytes")
            except EOFError as cause:
                raise ValueError("did not receive a valid HTTP request") from cause
        except ValueError:
            record = record_with("opening handshake failed", sys.exc_info())
        self.assertTrue(OneLineHandshakeErrors().filter(record))
        self.assertIsNone(record.exc_info)
        self.assertEqual(record.getMessage(),
                         "opening handshake failed: EOFError: stream ends after 0 bytes")

    def test_other_records_keep_their_traceback(self):
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            record = record_with("something else", sys.exc_info())
        self.assertTrue(OneLineHandshakeErrors().filter(record))
        self.assertIsNotNone(record.exc_info)

    def test_format_has_a_timestamp(self):
        self.assertTrue(FORMAT.startswith("%(asctime)s"))
