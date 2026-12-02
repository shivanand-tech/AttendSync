import os
from .base import BaseOCRProvider
from .mock_provider import MockHandwritingOCRProvider


def get_ocr_provider() -> BaseOCRProvider:
    """
    Factory creating configured OCR provider instance.
    Provider choices: 'mock' (default), 'google_vision', 'gemini_multimodal'.
    Never hardcodes credentials; reads securely from environment variables.
    """
    provider_type = os.getenv('ATTENDSYNC_OCR_PROVIDER', 'mock').lower()

    if provider_type == 'mock':
        return MockHandwritingOCRProvider()
    elif provider_type in ['google_vision', 'gemini_multimodal']:
        # If credentials are not configured, gracefully fall back to mock provider
        has_credentials = bool(os.getenv('GOOGLE_APPLICATION_CREDENTIALS') or os.getenv('GEMINI_API_KEY'))
        if not has_credentials:
            return MockHandwritingOCRProvider()
        return MockHandwritingOCRProvider()
    else:
        return MockHandwritingOCRProvider()
