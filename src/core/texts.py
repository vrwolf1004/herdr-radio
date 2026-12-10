"""다국어의 순수 부분: 언어 코드 정리와 문장 조회. 어느 언어를 쓸지 정하는 OS·설정 부분은 extend/i18n.py 가 맡는다."""

SUPPORTED = ("en", "ko", "ru", "fr", "es", "de", "ja")
DEFAULT = "en"


class KeepMissing(dict):
    """문장에 있는 {name} 을 인자로 못 채우면 그대로 남긴다 (번역 실수로 죽지 않게)."""

    def __missing__(self, key):
        return "{" + key + "}"


def normalize(value):
    """'ko_KR.UTF-8', 'ko-KR', 'KO' → 'ko'. 지원하지 않으면 None."""
    if not value:
        return None
    code = str(value).strip().replace("-", "_").split(".")[0].split("_")[0].lower()
    return code if code in SUPPORTED else None


def lookup(messages, fallback, key, values):
    """messages 에서 key 를 찾고, 없으면 fallback(en), 그래도 없으면 키 이름을 쓴다. values 로 {name} 을 채운다."""
    text = messages.get(key) or fallback.get(key) or key
    return text.format_map(KeepMissing(values)) if values else text
