"""herdr-radio 다국어 처리 (herdr-ai-feedbag 의 i18n 을 가져와 환경변수 이름만 바꿨다).

번역은 locales/<언어>.json 에 "키": "문장" 으로 둔다. 문장 안의 {name} 은 t() 의 인자로 채운다.

언어 결정 순서 (앞의 것이 있으면 그것을 쓴다)
  1. 환경변수 HERDR_RADIO_LANG
  2. 플러그인 설정 HERDR_PLUGIN_CONFIG_DIR/config.json 의 "lang"
  3. OS 언어 (Windows: GetUserDefaultUILanguage, Linux/macOS: LC_ALL / LC_MESSAGES / LANG)
  4. en (OS 언어를 지원하지 않거나 알 수 없을 때)

키가 현재 언어에 없으면 en, 그래도 없으면 키 이름을 그대로 보여 준다.
"""

import json
import locale
import os
import sys
from pathlib import Path

from core.texts import DEFAULT, SUPPORTED, lookup, normalize  # noqa: F401  (normalize, SUPPORTED: 기존 이름을 그대로 둔다)

# 이 파일은 extend 안에 있으므로 locales 는 두 단계 위에 있다.
LOCALES_DIR = Path(__file__).resolve().parent.parent / "locales"


def _from_plugin_config():
    config_dir = os.environ.get("HERDR_PLUGIN_CONFIG_DIR")
    if not config_dir:
        return None
    path = Path(config_dir) / "config.json"
    try:
        return normalize(json.loads(path.read_text(encoding="utf-8-sig")).get("lang"))
    except (OSError, ValueError, AttributeError):
        return None


def _from_os():
    if sys.platform == "win32":
        try:
            import ctypes

            language_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return normalize(locale.windows_locale.get(language_id))
        except (AttributeError, OSError):
            return None
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name)
        if value:
            # 처음 설정된 변수가 우선한다. 지원하지 않는 언어면 거기서 멈추고 en 으로 간다.
            return normalize(value)
    return None


def detect():
    return (normalize(os.environ.get("HERDR_RADIO_LANG"))
            or _from_plugin_config()
            or _from_os()
            or DEFAULT)


def _load(language):
    try:
        return json.loads((LOCALES_DIR / f"{language}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_fallback = _load(DEFAULT)
_language = DEFAULT
_messages = _fallback


def set_language(language):
    """언어를 바꾼다. 지원하지 않는 값이면 en."""
    global _language, _messages
    _language = normalize(language) or DEFAULT
    _messages = _fallback if _language == DEFAULT else _load(_language)


def language():
    return _language


def t(key, **values):
    return lookup(_messages, _fallback, key, values)


set_language(detect())
