import unittest
import os
from unittest.mock import patch
from Core.security import get_secret, sanitize_sensitive_data, get_user_credentials

class SecurityTests(unittest.TestCase):
    def test_get_secret_from_env(self):
        with patch.dict(os.environ, {"ORION_TEST_SECRET": "super_secret_val"}):
            self.assertEqual(get_secret("ORION_TEST_SECRET"), "super_secret_val")

    def test_get_secret_with_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(get_secret("NON_EXISTENT_KEY", default="fallback"), "fallback")

    def test_sanitize_sensitive_data(self):
        text = "My key is sk-proj-1234567890abcdef and password is SecretPassword123"
        sanitized = sanitize_sensitive_data(text, ["SecretPassword123", "sk-proj-1234567890abcdef"])
        self.assertNotIn("SecretPassword123", sanitized)
        self.assertNotIn("sk-proj-1234567890abcdef", sanitized)
        self.assertIn("[REDACTED]", sanitized)

    def test_get_user_credentials_does_not_throw_when_empty(self):
        with patch.dict(os.environ, {}, clear=True):
            creds = get_user_credentials()
            self.assertIsInstance(creds, dict)
            self.assertIn("email", creds)
            self.assertIn("passwords", creds)
            self.assertIsInstance(creds["passwords"], list)

if __name__ == "__main__":
    unittest.main()

