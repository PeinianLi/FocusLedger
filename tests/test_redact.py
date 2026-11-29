import unittest

from focusledger.services.redact import clean


class RedactionTests(unittest.TestCase):
    def test_sensitive_and_public_forms(self):
        for original, expected in (
            ("Send to amy+team@example.org", "Send to [email]"),
            ("https://alice:pwd@demo.example:8443/a/b?x=123#topic", "https://demo.example"),
            (r"Open C:\Users\Jane Doe\Private Project\plan.txt", "Open plan.txt"),
            (r"\\server\share\private\draft.md", "draft.md"),
            ("Open /home/agent/proj/draft.md", "Open draft.md"),
            ("~/private/plan.md", "plan.md"),
            ("Open /home/agent/one.txt and /usr/local/two.txt", "Open one.txt and two.txt"),
            ("https://something0123456789host.example.org/path", "https://something0123456789host.example.org"),
            ("ticket 123456; card 4321-6789-1234-5678", "ticket [number]; card [number]"),
            ("code 123 456 789", "code [number]"),
            ("aB31F754ABC9876F1EED40", "[token]"),
            ("Bearer sk-abcdefghij1234567890", "Bearer [token]"),
            ("Auth YmFzZTY0SW50ZXJuYWxLZXk=", "Auth [token]"),
            ("Auth QWxwaGFfQUJD/Q29kZTEyMzQ=", "Auth [token]"),
            ("Login sk-abcdef/ABC0123498765432", "Login [token]"),
            ("Hello AGENT, agentic work", "Hello [user], agentic work"),
            ("Meet on 2026-11-28 at noon", "Meet on 2026-11-28 at noon"),
            ("Version 3.12.4, issue 12345", "Version 3.12.4, issue 12345"),
            ("Please bring the meeting notes tomorrow.", "Please bring the meeting notes tomorrow."),
            ("[private browsing]", "[private browsing]"),
        ):
            with self.subTest(original=original):
                self.assertEqual(clean(original, "agent"), expected)

    def test_cleaning_precedes_truncation(self):
        prefix = "Heading " * 9
        self.assertEqual(clean(prefix + "long.username@notpublic.example"), prefix + "[email]")
        self.assertEqual(len(clean("A short sentence. " * 10)), 80)
