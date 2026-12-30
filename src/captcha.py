"""Lazy, local CPU recognition of IDM's four-character captcha."""
from functools import lru_cache
import re

from .errors import AuthenticationError, CaptchaRecognitionError


@lru_cache(maxsize=1)
def _get_ocr():
    try:
        import ddddocr
        return ddddocr.DdddOcr(show_ad=False, use_gpu=False)
    except ImportError:
        raise AuthenticationError('缺少验证码识别依赖，请使用当前 Python 安装 requirements.txt。') from None
    except Exception:
        raise AuthenticationError('验证码识别模型加载失败，请检查 ddddocr 和 ONNX Runtime 安装。') from None


def recognize_captcha(image: bytes) -> str:
    """Read image bytes in memory; no files or external OCR service."""
    if not isinstance(image, bytes) or not image:
        raise CaptchaRecognitionError('验证码图片为空或格式无效。')
    ocr = _get_ocr()
    try:
        result = ocr.classification(image)
    except Exception:
        raise CaptchaRecognitionError('验证码图片识别失败。') from None
    if not isinstance(result, str) or not re.fullmatch(r'[A-Za-z0-9]{4}', result.strip()):
        raise CaptchaRecognitionError('验证码识别结果不是四位字母或数字。')
    return result.strip()
