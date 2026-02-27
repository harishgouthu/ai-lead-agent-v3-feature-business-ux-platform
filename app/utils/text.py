import re

INJECTION_PATTERNS = [r'<\s*system\s*>', r'\[INST\]', r'<\/?INST>']


def sanitize_text(text: str, max_len: int = 1000) -> str:
    cleaned = text.strip()[:max_len]
    for pattern in INJECTION_PATTERNS:
        cleaned = re.sub(pattern, '', cleaned, flags=re.IGNORECASE)
    return cleaned
