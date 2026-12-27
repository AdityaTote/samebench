from datetime import UTC, datetime
from email.utils import parsedate_to_datetime


def retry_delay(header: str | None) -> float:
    if not header:
        return 0
    if header.isascii() and header.isdecimal() and len(header) <= 10:
        return min(float(header), 900)
    try:
        retry_at = parsedate_to_datetime(header)
        if retry_at.tzinfo is not None:
            return max(0, min((retry_at - datetime.now(UTC)).total_seconds(), 900))
    except (ValueError, OverflowError):
        pass
    return 0
