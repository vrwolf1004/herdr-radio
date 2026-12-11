from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from core import i18n  # noqa: E402

LOCALES = SRC / "locales"


def load(name):
    return json.loads((LOCALES / f"{name}.json").read_text(encoding="utf-8"))


class DetectOrderTest(unittest.TestCase):
    """언어 결정 순서: 환경변수 → config.json 의 lang → OS → en. 테스트는 환경변수 고정(en)을 풀고 직접 정한다."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        Path(self.directory.name, "config.json").write_text(json.dumps({"lang": "ja"}), encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"HERDR_PLUGIN_CONFIG_DIR": self.directory.name})
        self.env.start()
        os.environ.pop("HERDR_RADIO_LANG", None)
        self.from_os = mock.patch.object(i18n, "_from_os", return_value="ru").start()

    def tearDown(self):
        mock.patch.stopall()
        self.env.stop()
        self.directory.cleanup()

    def test_environment_variable_wins(self):
        os.environ["HERDR_RADIO_LANG"] = "ko"
        self.assertEqual(i18n.detect(), "ko")

    def test_config_file_wins_over_os(self):
        self.assertEqual(i18n.detect(), "ja")
        self.from_os.assert_not_called()

    def test_os_language_used_without_env_or_config(self):
        os.environ.pop("HERDR_PLUGIN_CONFIG_DIR")
        self.assertEqual(i18n.detect(), "ru")

    def test_falls_back_to_english_when_nothing_is_supported(self):
        os.environ.pop("HERDR_PLUGIN_CONFIG_DIR")
        self.from_os.return_value = None
        self.assertEqual(i18n.detect(), "en")


class SwitchAndFallbackTest(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("en")

    def test_set_language_switches_messages_and_back(self):
        i18n.set_language("ko")
        self.assertEqual(i18n.language(), "ko")
        self.assertEqual(i18n.t("msg.volume_fail"), load("ko")["msg.volume_fail"])
        i18n.set_language("en")
        self.assertEqual(i18n.t("msg.volume_fail"), load("en")["msg.volume_fail"])

    def test_unsupported_language_becomes_english(self):
        i18n.set_language("xx")
        self.assertEqual(i18n.language(), "en")

    def test_missing_key_falls_back_to_english_then_shows_key_name(self):
        i18n.set_language("ko")
        with mock.patch.object(i18n, "_messages", {}):
            self.assertEqual(i18n.t("msg.volume_fail"), load("en")["msg.volume_fail"])
            self.assertEqual(i18n.t("no.such.key"), "no.such.key")

    def test_volume_message_is_translated_and_filled(self):
        for language in ("en", "ko", "ja", "ru", "fr", "es", "de"):
            with self.subTest(language=language):
                i18n.set_language(language)
                text = i18n.t("msg.volume", level=42)
                self.assertIn("42", text)
                self.assertEqual(text, load(language)["msg.volume"].format(level=42))
        i18n.set_language("ko")
        self.assertNotEqual(i18n.t("msg.volume", level=1), load("en")["msg.volume"].format(level=1))


INTRO_KEYS = ["intro.title", "intro.item.timekit", "intro.item.radio", "intro.item.talk", "intro.footer"]


class IntroKeysTest(unittest.TestCase):
    def test_every_language_has_intro_text_that_is_not_english_copy(self):
        english = load("en")
        for path in sorted(LOCALES.glob("*.json")):
            messages = load(path.stem)
            for key in INTRO_KEYS:
                with self.subTest(language=path.stem, key=key):
                    self.assertIn(key, messages)
                    if path.stem != "en":
                        self.assertNotEqual(messages[key], english[key])


if __name__ == "__main__":
    unittest.main()
