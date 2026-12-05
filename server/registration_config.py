"""Offline registration policy. Durations are in seconds, similarities in percent."""

from dataclasses import dataclass


FINGERPRINT_FIELDS = {
    "platform": r"(?:windows|mac|ios|android|linux|chromeos)",
    "browser": r"(?:edge|firefox|chrome|safari|opera)",
    "language": r"[a-z]{2,3}(?:-[a-z0-9]{2,8}){0,3}",
    "zone": r"[a-z][a-z0-9_+/-]{1,63}",
    "screen": r"(?:[1-9]|[1-3][0-9])x(?:[1-9]|[1-3][0-9])",
    "cores": r"(?:1|2|4|8|16|32)",
    "touch": r"(?:yes|no)",
    "depth": r"(?:16|24|30|32)",
}


@dataclass(frozen=True)
class RegistrationPolicy:
    device_cap: int = 60
    mac_points: int = 50
    browser_points: int = 45
    fingerprint_bands: tuple = ((85, 20), (70, 10))
    fingerprint_min_fields: int = 6
    network_cap: int = 20
    ip_bands: tuple = ((600, 15), (7200, 10), (86400, 5))
    network_burst_count: int = 3
    network_burst_points: int = 5
    behavior_cap: int = 40
    behavior_window: int = 600
    attempt_bands: tuple = ((4, 30), (3, 20), (2, 10))
    captcha_failure_count: int = 3
    captcha_failure_points: int = 10
    wait_bands: tuple = ((80, 3600), (70, 900), (60, 300), (50, 120), (25, 0))
    admin_score: int = 90
    captcha_ttl: int = 300
    captcha_length: int = 5
    captcha_alphabet: str = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    admin_code_ttl: int = 600
    admin_code_bytes: int = 6
    attempts_ttl: int = 86400
    ip_ttl: int = 7 * 86400
    fingerprint_ttl: int = 60 * 86400
    audit_ttl: int = 60 * 86400
    case_ttl: int = 86400
    exception_ttl: int = 86400
    browser_cookie_ttl: int = 365 * 86400
    cleanup_interval: int = 300
    max_concurrent_requests: int = 2
    history_page_size: int = 200


POLICY = RegistrationPolicy()
