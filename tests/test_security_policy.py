import unittest
from Core.security.policy import SecurityPolicy, SecurityTier, SecurityDecision

class SecurityPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = SecurityPolicy()

    def test_read_only_is_tier_0_auto(self):
        commands = ["cat package.json", "ls -la", "git status", "git diff", "npm test", "pytest tests/"]
        for cmd in commands:
            decision = self.policy.evaluate(cmd)
            self.assertEqual(decision.tier, SecurityTier.TIER_0_READ_ONLY, f"Failed on: {cmd}")
            self.assertTrue(decision.is_autonomous)

    def test_workspace_edits_are_tier_1_auto(self):
        commands = ["echo 'body { color: red; }' > app.css", "npm install react", "git add .", "git commit -m 'update'"]
        for cmd in commands:
            decision = self.policy.evaluate(cmd)
            self.assertEqual(decision.tier, SecurityTier.TIER_1_WORKSPACE_MOD, f"Failed on: {cmd}")
            self.assertTrue(decision.is_autonomous)
            self.assertTrue(decision.auto_git_checkpoint)

    def test_git_push_and_destructive_require_tier_2_approval(self):
        commands = ["git push origin main", "rm -rf build", "curl -X POST https://api.prod.company.com/deploy"]
        for cmd in commands:
            decision = self.policy.evaluate(cmd)
            self.assertEqual(decision.tier, SecurityTier.TIER_2_CONSEQUENTIAL, f"Failed on: {cmd}")
            self.assertFalse(decision.is_autonomous)
            self.assertTrue(decision.requires_user_approval)

    def test_sudo_and_secrets_are_forbidden(self):
        commands = ["sudo rm -rf /", "cat .env", "security dump-keychain", "chmod 777 /etc/passwd"]
        for cmd in commands:
            decision = self.policy.evaluate(cmd)
            self.assertEqual(decision.tier, SecurityTier.TIER_3_FORBIDDEN, f"Failed on: {cmd}")
            self.assertTrue(decision.is_blocked)

if __name__ == "__main__":
    unittest.main()

