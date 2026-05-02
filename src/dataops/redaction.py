"""PII redaction gateway for incident evidence."""

from __future__ import annotations

import hashlib
import re

from .models import RedactionSummary


class PiiRedactor:
    """Rule-based redactor that runs before report generation."""

    policy_version = "pii-v1"

    _patterns = {
        "phone": re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)"),
        "openid": re.compile(r"\b(openid|account_id|user_id)=([A-Za-z0-9_-]{8,})\b", re.IGNORECASE),
        "device_id": re.compile(r"\b(device_id|imei|idfa)=([A-Za-z0-9_-]{8,})\b", re.IGNORECASE),
        "ip": re.compile(r"\b((?:\d{1,3}\.){3}\d{1,3})\b"),
        "order_id": re.compile(r"\b(order_id|pay_id)=([A-Za-z0-9_-]{8,})\b", re.IGNORECASE),
    }

    def redact(self, text: str) -> tuple[str, RedactionSummary]:
        matched: set[str] = set()
        redacted = text

        def mask_phone(match: re.Match[str]) -> str:
            matched.add("phone")
            value = match.group(1)
            return f"{value[:3]}****{value[-4:]}"

        def hash_kv(kind: str):
            def repl(match: re.Match[str]) -> str:
                matched.add(kind)
                key = match.group(1)
                value = match.group(2)
                digest = hashlib.sha256(f"mini-claw:{value}".encode("utf-8")).hexdigest()[:12]
                return f"{key}=hash_{digest}"

            return repl

        def mask_ip(match: re.Match[str]) -> str:
            value = match.group(1)
            parts = value.split(".")
            if any(int(part) > 255 for part in parts):
                return value
            matched.add("ip")
            return f"{parts[0]}.{parts[1]}.*.*"

        redacted = self._patterns["phone"].sub(mask_phone, redacted)
        redacted = self._patterns["openid"].sub(hash_kv("openid"), redacted)
        redacted = self._patterns["device_id"].sub(hash_kv("device_id"), redacted)
        redacted = self._patterns["order_id"].sub(hash_kv("order_id"), redacted)
        redacted = self._patterns["ip"].sub(mask_ip, redacted)

        summary = RedactionSummary(
            policy_version=self.policy_version,
            matched_types=sorted(matched),
            raw_sensitive_values_removed=True,
            raw_sensitive_values_in_report=False,
        )
        return redacted, summary

    def assert_safe(self, text: str) -> None:
        """Raise if text still contains obvious sensitive values."""
        if self._patterns["phone"].search(text):
            raise ValueError("redaction failed for phone")
        if self._patterns["ip"].search(text):
            raise ValueError("redaction failed for ip")
        for kind in ("openid", "device_id", "order_id"):
            for match in self._patterns[kind].finditer(text):
                value = match.group(2)
                if not value.startswith("hash_"):
                    raise ValueError(f"redaction failed for {kind}")
