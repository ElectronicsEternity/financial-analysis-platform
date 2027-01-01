"""Feature switches apply to server processing as well as the display."""
from pathlib import Path
import json
import os


def filing_insights_enabled():
    override = os.getenv('FILING_INSIGHTS_ENABLED')
    if override is not None:
        return override.strip().lower() in ('1', 'true', 'yes', 'on')
    try:
        settings = json.loads((Path(__file__).parent / 'config' / 'features.json').read_text(encoding='utf-8'))
        return settings.get('filing_insights_enabled') is True
    except (OSError, ValueError, AttributeError):
        return False  # Missing/invalid configuration must not enable paid work.


def require_filing_insights():
    if not filing_insights_enabled():
        raise ValueError('Filing insights are disabled. Saved filings and interpretations have been kept.')
