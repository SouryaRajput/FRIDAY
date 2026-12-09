"""
ORION Security & Credential Manager
Provides centralized secret access, sensitive data sanitization,
and eliminates hardcoded credentials across the codebase.
"""

import os
import re
from typing import Optional, List, Dict
from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv()

# Track known secrets in memory for automatic redacting
_KNOWN_SECRETS: set[str] = set()


def register_secret(secret_value: str) -> None:
    """Register a secret value so that sanitize_sensitive_data redacts it."""
    if secret_value and len(secret_value.strip()) >= 4:
        _KNOWN_SECRETS.add(secret_value.strip())


def get_secret(key: str, default: Optional[str] = None) -> Optional[str]:
    """
    Retrieve a secret from environment variables.
    Registers the retrieved secret into the sanitization filter.
    """
    val = os.environ.get(key)
    if val is not None and val.strip():
        register_secret(val)
        return val.strip()

    return default


def sanitize_sensitive_data(text: str, extra_secrets: Optional[List[str]] = None) -> str:
    """
    Redact all known secrets and high-entropy API key patterns from text.
    """
    if not text:
        return ""

    sanitized = text

    # Collect all secrets to redact
    all_secrets = set(_KNOWN_SECRETS)
    if extra_secrets:
        for s in extra_secrets:
            if s and len(s.strip()) >= 4:
                all_secrets.add(s.strip())

    for secret in sorted(all_secrets, key=len, reverse=True):
        if secret in sanitized:
            sanitized = sanitized.replace(secret, "[REDACTED]")

    # Generic pattern matching for common API keys (Groq, OpenAI, Gemini, etc.)
    sanitized = re.sub(r'gsk_[a-zA-Z0-9]{20,}', '[REDACTED_API_KEY]', sanitized)
    sanitized = re.sub(r'sk-[a-zA-Z0-9]{20,}', '[REDACTED_API_KEY]', sanitized)
    sanitized = re.sub(r'AIzaSy[a-zA-Z0-9_-]{33}', '[REDACTED_API_KEY]', sanitized)

    return sanitized


def get_user_credentials() -> Dict[str, any]:
    """
    Retrieve user credentials from environment variables safely.
    Returns:
        dict: {"email": str, "passwords": list[str]}
    """
    email = get_secret("FRIDAY_USER_EMAIL", default="") or get_secret("ORION_USER_EMAIL", default="")
    
    # Support multiple passwords via comma-separated FRIDAY_USER_PASSWORDS / ORION_USER_PASSWORDS or single password
    passwords_str = get_secret("FRIDAY_USER_PASSWORDS", default="") or get_secret("ORION_USER_PASSWORDS", default="")
    passwords: List[str] = []
    
    if passwords_str:
        passwords.extend([p.strip() for p in passwords_str.split(",") if p.strip()])
        
    single_password = get_secret("FRIDAY_USER_PASSWORD", default="") or get_secret("ORION_USER_PASSWORD", default="")
    if single_password and single_password not in passwords:
        passwords.append(single_password)

    for p in passwords:
        register_secret(p)
    if email:
        register_secret(email)

    return {
        "email": email,
        "passwords": passwords
    }
