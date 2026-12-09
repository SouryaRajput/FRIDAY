"""
Quota and rate-limit tracking for model providers.
Tracks 429, 402, and transient outages to enable automated failover.
"""

import time
import threading
from typing import Dict, Optional


class QuotaTracker:
    def __init__(self, default_cooldown_seconds: float = 60.0):
        self.default_cooldown_seconds = default_cooldown_seconds
        self._cooldowns: Dict[str, float] = {}  # provider_name -> cooldown_until_timestamp
        self._consecutive_failures: Dict[str, int] = {}
        self._lock = threading.Lock()

    def record_failure(self, provider_name: str, status_code: Optional[int] = None, custom_cooldown: Optional[float] = None) -> float:
        """
        Record a failure (e.g. 429 Rate Limit or 402 Payment Required).
        Returns the duration of the assigned cooldown.
        """
        with self._lock:
            failures = self._consecutive_failures.get(provider_name, 0) + 1
            self._consecutive_failures[provider_name] = failures

            # Calculate backoff: e.g. 60s * 1.5^(failures-1) capped at 600s
            cooldown = custom_cooldown or (self.default_cooldown_seconds * (1.5 ** (failures - 1)))
            cooldown = min(cooldown, 600.0)

            until = time.time() + cooldown
            self._cooldowns[provider_name] = until
            return cooldown

    def record_success(self, provider_name: str) -> None:
        """Reset consecutive failures upon a successful request."""
        with self._lock:
            self._consecutive_failures[provider_name] = 0
            self._cooldowns.pop(provider_name, None)

    def is_cooling_down(self, provider_name: str) -> bool:
        """Check if a provider is currently in a cooldown period."""
        with self._lock:
            until = self._cooldowns.get(provider_name)
            if until is None:
                return False
            if time.time() >= until:
                # Cooldown expired
                self._cooldowns.pop(provider_name, None)
                return False
            return True

    def get_remaining_cooldown(self, provider_name: str) -> float:
        """Return remaining seconds in cooldown, or 0.0 if not cooling down."""
        with self._lock:
            until = self._cooldowns.get(provider_name)
            if not until:
                return 0.0
            return max(0.0, until - time.time())

