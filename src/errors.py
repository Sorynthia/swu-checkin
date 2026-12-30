class XuegongError(Exception):
    """An actionable error without raw credentials or response dumps."""


class ProtocolError(XuegongError):
    pass


class BusinessError(XuegongError):
    pass


class AuthenticationError(XuegongError):
    pass


class CaptchaRecognitionError(AuthenticationError):
    """A captcha image can be refreshed without submitting credentials."""


class ProtectionError(XuegongError):
    pass


class OutcomeUnknown(XuegongError):
    """A POST might have reached the server. Do not submit it again blindly."""
