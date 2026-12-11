import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
os.environ.setdefault("HERDR_RADIO_LANG", "en")

from extend import radio  # noqa: E402
from core import i18n  # noqa: E402

STATION = {"name": "New FM", "url": "https://new.example/stream"}


class SaveStationTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name, "config.json")
        self.patch = mock.patch.object(radio, "config_dir_path", return_value=self.directory.name)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.directory.cleanup()

    def test_refuses_broken_json_and_leaves_file_unchanged(self):
        broken = '{"genres": ["jazz"], "stations": ['
        self.path.write_text(broken, encoding="utf-8")
        with self.assertRaises(radio.ConfigRefused):
            radio.save_station(STATION)
        self.assertEqual(self.path.read_text(encoding="utf-8"), broken)

    def test_empty_file_is_treated_as_empty_config(self):
        self.path.write_bytes(b"")
        self.assertTrue(radio.save_station(STATION))
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["stations"], [{"name": STATION["name"], "url": STATION["url"]}])

    def test_whitespace_only_file_is_treated_as_empty_config(self):
        self.path.write_text(" \n\t\n", encoding="utf-8")
        self.assertTrue(radio.save_station(STATION))
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(len(data["stations"]), 1)

    def test_keeps_other_keys_and_appends_station(self):
        self.path.write_text(json.dumps({
            "genres": ["jazz"], "theme": "amber",
            "stations": [{"name": "Old", "url": "https://old.example"}],
        }), encoding="utf-8")
        self.assertTrue(radio.save_station(STATION))
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["genres"], ["jazz"])
        self.assertEqual(data["theme"], "amber")
        self.assertEqual([item["url"] for item in data["stations"]],
                         ["https://old.example", STATION["url"]])

    def test_refuses_when_stations_is_not_a_list_and_keeps_other_keys(self):
        original = {"stations": "oops", "genres": ["rock"]}
        self.path.write_text(json.dumps(original), encoding="utf-8")
        with self.assertRaises(radio.ConfigRefused):
            radio.save_station(STATION)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), original)

    def test_refuses_when_top_level_is_not_an_object(self):
        self.path.write_text("[1, 2]", encoding="utf-8")
        with self.assertRaises(radio.ConfigRefused):
            radio.save_station(STATION)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "[1, 2]")

    def test_unreadable_file_is_refused_not_overwritten(self):
        self.path.write_text('{"genres": ["jazz"]}', encoding="utf-8")
        with mock.patch.object(radio, "open", create=True, side_effect=PermissionError("denied")):
            with self.assertRaises(radio.ConfigRefused):
                radio.save_station(STATION)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"genres": ["jazz"]})

    def test_creates_file_when_missing(self):
        self.assertTrue(radio.save_station(STATION))
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["stations"], [{"name": STATION["name"], "url": STATION["url"]}])

    def test_already_saved_returns_false_without_rewriting(self):
        self.path.write_text(json.dumps({"stations": [{"name": "New", "url": STATION["url"]}]}), encoding="utf-8")
        mtime = self.path.stat().st_mtime_ns
        self.assertFalse(radio.save_station(STATION))
        self.assertEqual(self.path.stat().st_mtime_ns, mtime)

    def test_write_uses_temp_file_and_leaves_no_leftovers(self):
        self.path.write_text('{"genres": []}', encoding="utf-8")
        with mock.patch.object(radio.os, "replace", wraps=os.replace) as replace:
            radio.save_station(STATION)
        replace.assert_called_once()
        self.assertEqual(replace.call_args.args[1], str(self.path))
        self.assertEqual(sorted(os.listdir(self.directory.name)), ["config.json"])

    def test_failed_write_keeps_original_and_removes_temp(self):
        original = '{"genres": ["jazz"], "stations": []}'
        self.path.write_text(original, encoding="utf-8")
        with mock.patch.object(radio.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                radio.save_station(STATION)
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)
        self.assertEqual(sorted(os.listdir(self.directory.name)), ["config.json"])

    def test_pick_station_shows_message_when_refused(self):
        self.path.write_text("{broken", encoding="utf-8")
        options = [STATION]
        out = io.StringIO()
        with redirect_stdout(out):
            handled = radio.pick_station(None, options, "a 1")
        self.assertTrue(handled)
        self.assertIn(i18n.t("msg.save_failed", error="x").split(":")[0], out.getvalue())
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{broken")


class FakePipe:
    """Windows 이름 있는 파이프를 흉내 낸다. readline 은 release 가 설정될 때까지 막힌다."""

    def __init__(self, reply=None, release=None):
        self.reply = reply
        self.release = release
        self.written = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def write(self, data):
        self.written.append(data)

    def readline(self):
        if self.release is not None:
            self.release.wait(5)
        return self.reply or b""


class WindowsMpvTimeoutTest(unittest.TestCase):
    def setUp(self):
        self.releases = []

    def tearDown(self):
        for event in self.releases:
            event.set()

    def blocked(self):
        event = threading.Event()
        self.releases.append(event)
        return event

    def test_reply_is_returned_when_mpv_answers(self):
        pipe = FakePipe(reply=b'{"data": 50, "error": "success"}\n')
        self.assertEqual(radio.read_line_with_timeout(pipe, 1), b'{"data": 50, "error": "success"}\n')

    def test_read_gives_up_after_the_time_limit(self):
        pipe = FakePipe(release=self.blocked())
        started = time.monotonic()
        self.assertIsNone(radio.read_line_with_timeout(pipe, 0.1))
        self.assertLess(time.monotonic() - started, 1.0)

    def test_send_mpv_returns_none_when_windows_pipe_is_silent(self):
        pipe = FakePipe(release=self.blocked())
        with mock.patch.object(radio.os, "name", "nt"), \
             mock.patch.object(radio, "open", create=True, return_value=pipe), \
             mock.patch.object(radio, "MPV_REPLY_SECONDS", 0.1):
            started = time.monotonic()
            self.assertIsNone(radio.send_mpv(mock.Mock(), ["get_property", "volume"]))
            self.assertLess(time.monotonic() - started, 1.0)
        self.assertTrue(pipe.written)  # 명령은 보냈다

    def test_send_mpv_parses_windows_reply(self):
        pipe = FakePipe(reply=b'{"data": 30, "error": "success"}\n')
        with mock.patch.object(radio.os, "name", "nt"), \
             mock.patch.object(radio, "open", create=True, return_value=pipe):
            self.assertEqual(radio.send_mpv(mock.Mock(), ["get_property", "volume"]),
                             {"data": 30, "error": "success"})


if __name__ == "__main__":
    unittest.main()
