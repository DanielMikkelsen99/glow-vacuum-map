"""Exceptions raised by the Xiaomi cloud connector."""

from __future__ import annotations

from dataclasses import dataclass


class XiaomiCloudError(Exception):
    """Base error."""


class FailedConnectionError(XiaomiCloudError):
    """Network problem talking to the cloud."""


class InvalidCredentialsError(XiaomiCloudError):
    """Wrong username or password."""


class FailedLoginError(XiaomiCloudError):
    """Login failed, or the session expired."""


class MapDownloadError(XiaomiCloudError):
    """The map could not be fetched."""


class MapParseError(XiaomiCloudError):
    """The map was fetched but could not be decoded."""


@dataclass
class TwoFactorRequired(XiaomiCloudError):
    """Xiaomi sent a code by e-mail; continue_login_with_two_factor() finishes."""

    url: str
    headers: dict[str, str]
    context: str


@dataclass
class CaptchaRequired(XiaomiCloudError):
    """Xiaomi wants a captcha; continue_login_with_captcha() finishes."""

    url: str
    image_data: bytes
