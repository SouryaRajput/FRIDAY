"""
Tiered Capability Security Policy Enforcement
Evaluates shell commands and agent tool requests against safety tiers:
Tier 0 (Read-Only auto)
Tier 1 (Safe Workspace Modifications auto with git checkpoints)
Tier 2 (Consequential / Irreversible operations requiring user approval)
Tier 3 (Forbidden operations strictly blocked)
"""

import re
from enum import Enum
from dataclasses import dataclass
from typing import Optional


class SecurityTier(Enum):
    TIER_0_READ_ONLY = "tier_0_read_only"
    TIER_1_WORKSPACE_MOD = "tier_1_workspace_mod"
    TIER_2_CONSEQUENTIAL = "tier_2_consequential"
    TIER_3_FORBIDDEN = "tier_3_forbidden"


@dataclass
class SecurityDecision:
    command: str
    tier: SecurityTier
    is_autonomous: bool
    auto_git_checkpoint: bool
    requires_user_approval: bool
    is_blocked: bool
    reason: str


class SecurityPolicy:
    # ── TIER 3: FORBIDDEN ──
    FORBIDDEN_PATTERNS = [
        r'\bsudo\b',
        r'(dump-keychain|security\s+find-generic-password)',
        r'(^|\s|\/)\.env(\b|\s|$)',
        r'(id_rsa|id_ed25519)',
        r'chmod\s+[0-7]{3,4}\s+/(etc|usr|bin|sbin|var)',
        r'rm\s+-[rf]{1,2}\s+/',
        r'\b(mkfs|dd\s+if=)\b',
    ]

    # ── TIER 2: CONSEQUENTIAL (REQUIRES APPROVAL) ──
    CONSEQUENTIAL_PATTERNS = [
        r'\bgit\s+push\b',
        r'\brm\s+-[rf]{1,2}\b',
        r'\b(deploy|publish|release|prod)\b',
        r'\bcurl\b.*\b(-X\s+(POST|PUT|DELETE|PATCH)|--request)\b',
        r'\b(drop\s+database|drop\s+table|truncate)\b',
        r'\b(npm|yarn|pnpm)\s+publish\b',
    ]

    # ── TIER 1: WORKSPACE MODIFICATIONS (AUTONOMOUS + GIT CHECKPOINT) ──
    WORKSPACE_MOD_PATTERNS = [
        r'>\s*[a-zA-Z0-9_\-\.\/]+',  # File write/redirection
        r'\b(npm|pnpm|yarn)\s+(install|add|update)\b',
        r'\bpip(3)?\s+install\b',
        r'\bgit\s+(add|commit|stash|checkout|branch)\b',
        r'\b(touch|mkdir|cp|mv)\b',
        r'\bsed\s+-i\b',
    ]

    # ── TIER 0: READ ONLY (AUTONOMOUS) ──
    READ_ONLY_PREFIXES = [
        "cat ", "ls ", "pwd", "whoami", "which ", "where ",
        "ifconfig", "git status", "git diff", "git log", "git branch",
        "npm test", "npm run test", "pytest", "python3 -m unittest",
        "node -v", "python3 --version", "echo ", "uname", "dig ", "nslookup "
    ]

    def evaluate(self, command: str) -> SecurityDecision:
        clean = command.strip()
        lower = clean.lower()

        # 1. Check Tier 3 Forbidden
        for pattern in self.FORBIDDEN_PATTERNS:
            if re.search(pattern, lower):
                return SecurityDecision(
                    command=clean,
                    tier=SecurityTier.TIER_3_FORBIDDEN,
                    is_autonomous=False,
                    auto_git_checkpoint=False,
                    requires_user_approval=False,
                    is_blocked=True,
                    reason=f"Matched forbidden security rule: {pattern}"
                )

        # 2. Check Tier 2 Consequential
        for pattern in self.CONSEQUENTIAL_PATTERNS:
            if re.search(pattern, lower):
                return SecurityDecision(
                    command=clean,
                    tier=SecurityTier.TIER_2_CONSEQUENTIAL,
                    is_autonomous=False,
                    auto_git_checkpoint=True,
                    requires_user_approval=True,
                    is_blocked=False,
                    reason=f"Consequential operation requires user approval: {pattern}"
                )

        # 3. Check Tier 1 Workspace Modifications
        for pattern in self.WORKSPACE_MOD_PATTERNS:
            if re.search(pattern, lower):
                return SecurityDecision(
                    command=clean,
                    tier=SecurityTier.TIER_1_WORKSPACE_MOD,
                    is_autonomous=True,
                    auto_git_checkpoint=True,
                    requires_user_approval=False,
                    is_blocked=False,
                    reason="Safe workspace modification (git checkpointed)"
                )

        # Check for shell chaining or pipes into interpreters
        if re.search(r'\|\s*(sh|bash|zsh|python|eval)\b', lower) or re.search(r';|\&\&|\|\|', lower):
            return SecurityDecision(
                command=clean,
                tier=SecurityTier.TIER_2_CONSEQUENTIAL,
                is_autonomous=False,
                auto_git_checkpoint=True,
                requires_user_approval=True,
                is_blocked=False,
                reason="Chained or piped shell execution requires user approval"
            )

        # 4. Check Tier 0 Read Only
        for prefix in self.READ_ONLY_PREFIXES:
            if lower.startswith(prefix.strip()) and not re.search(r'>\s*', lower):
                return SecurityDecision(
                    command=clean,
                    tier=SecurityTier.TIER_0_READ_ONLY,
                    is_autonomous=True,
                    auto_git_checkpoint=False,
                    requires_user_approval=False,
                    is_blocked=False,
                    reason="Safe read-only command"
                )

        # Default: Unknown commands fall into Tier 2 (Consequential / Approval required)
        return SecurityDecision(
            command=clean,
            tier=SecurityTier.TIER_2_CONSEQUENTIAL,
            is_autonomous=False,
            auto_git_checkpoint=True,
            requires_user_approval=True,
            is_blocked=False,
            reason="Unrecognized command treated as consequential"
        )
