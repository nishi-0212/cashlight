import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("APP_SECRET", "test-secret-for-unit-tests-only")

from app import auth
from app.security import TokenCipher


class AuthTests(unittest.TestCase):
    def test_password_round_trip(self):
        h = auth.hash_password("correct horse battery")
        self.assertTrue(auth.verify_password("correct horse battery", h))
        self.assertFalse(auth.verify_password("wrong", h))
        self.assertNotEqual(h, auth.hash_password("correct horse battery"))  # salted

    def test_garbage_hash_is_rejected_not_raised(self):
        self.assertFalse(auth.verify_password("x", "not-a-hash"))

    def test_token_round_trip_and_tamper(self):
        t = auth.make_token("u1", "o1")
        self.assertEqual(auth.parse_token(t)["o"], "o1")
        payload, sig = t.split(".")
        with self.assertRaises(PermissionError):
            auth.parse_token(payload + "." + sig[:-2] + "AA")
        with self.assertRaises(PermissionError):
            auth.parse_token("garbage")

    def test_token_expiry(self):
        t = auth.make_token("u1", "o1", ttl_seconds=-10)
        with self.assertRaises(PermissionError):
            auth.parse_token(t)

    def test_token_signed_with_other_secret_rejected(self):
        t = auth.make_token("u1", "o1", secret=b"other")
        with self.assertRaises(PermissionError):
            auth.parse_token(t)

    def test_token_cipher(self):
        from cryptography.fernet import Fernet
        c = TokenCipher(Fernet.generate_key().decode())
        enc = c.encrypt("refresh-token")
        self.assertNotIn("refresh-token", enc)
        self.assertEqual(c.decrypt(enc), "refresh-token")
        with self.assertRaises(ValueError):
            TokenCipher(Fernet.generate_key().decode()).decrypt(enc)
        with self.assertRaises(ValueError):
            TokenCipher("")


if __name__ == "__main__":
    unittest.main()


class DotenvTests(unittest.TestCase):
    def test_loader_parses_and_does_not_override(self):
        import tempfile
        from app.config import load_dotenv
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / ".env"
            f.write_text('# comment\nCF_TEST_A=1\nCF_TEST_B="quoted value"\n\nCF_TEST_C=keep-me # not a comment\nbadline\n', encoding="utf-8")
            os.environ["CF_TEST_A"] = "already"
            load_dotenv(f)
            self.assertEqual(os.environ["CF_TEST_A"], "already")
            self.assertEqual(os.environ["CF_TEST_B"], "quoted value")
            self.assertEqual(os.environ["CF_TEST_C"], "keep-me # not a comment")
