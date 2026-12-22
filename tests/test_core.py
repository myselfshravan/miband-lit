"""Hardware-free checks for the pure logic in miband-lit.

Run from the repo root:
    ./venv/bin/python -m unittest discover tests

`bleak` and `Crypto` are replaced with stand-ins before import, so these tests
need no Bluetooth stack, no band and no extra packages. The store tests use a
throwaway SQLite file, never the real miband.db.
"""
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _stub_modules():
    if "bleak" not in sys.modules:
        bleak = types.ModuleType("bleak")
        bleak.BleakClient = object
        bleak.BleakScanner = object
        sys.modules["bleak"] = bleak
    if "Crypto" not in sys.modules:
        crypto = types.ModuleType("Crypto")
        cipher = types.ModuleType("Crypto.Cipher")
        cipher.AES = types.SimpleNamespace(MODE_ECB=1, new=None)
        crypto.Cipher = cipher
        sys.modules["Crypto"] = crypto
        sys.modules["Crypto.Cipher"] = cipher


_stub_modules()

import store  # noqa: E402
import band_service  # noqa: E402
import wiz_pulse  # noqa: E402


class TempStoreMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = store.DB_PATH
        store.DB_PATH = Path(self._tmp.name) / "test.db"
        store.init_db()

    def tearDown(self):
        store.DB_PATH = self._orig_db
        self._tmp.cleanup()


class BpmToRgbTest(unittest.TestCase):
    def test_low_end_is_green(self):
        self.assertEqual(wiz_pulse.bpm_to_rgb(70, 70, 110), (0, 255, 0))

    def test_high_end_is_red(self):
        self.assertEqual(wiz_pulse.bpm_to_rgb(110, 70, 110), (255, 0, 0))

    def test_midpoint_is_yellow(self):
        r, g, b = wiz_pulse.bpm_to_rgb(90, 70, 110)
        self.assertEqual((r, g, b), (255, 255, 0))

    def test_out_of_range_is_clamped(self):
        self.assertEqual(wiz_pulse.bpm_to_rgb(30, 70, 110), (0, 255, 0))
        self.assertEqual(wiz_pulse.bpm_to_rgb(200, 70, 110), (255, 0, 0))


class AutoRangeTest(TempStoreMixin, unittest.TestCase):
    def test_falls_back_without_enough_data(self):
        store.add_reading(80)
        self.assertEqual(wiz_pulse.auto_range((70.0, 110.0)), (70.0, 110.0))

    def test_tracks_recent_spread(self):
        for bpm in (80, 95, 104):
            store.add_reading(bpm)
        self.assertEqual(wiz_pulse.auto_range((70.0, 110.0)), (80.0, 104.0))

    def test_enforces_minimum_span(self):
        for bpm in (88, 90, 92):
            store.add_reading(bpm)
        lo, hi = wiz_pulse.auto_range((70.0, 110.0))
        self.assertEqual(hi - lo, wiz_pulse.MIN_SPAN)
        self.assertEqual((lo + hi) / 2, 90.0)


class StoreRoundTripTest(TempStoreMixin, unittest.TestCase):
    def test_readings(self):
        self.assertIsNone(store.latest_reading())
        store.add_reading(72, ts=1000.0)
        store.add_reading(75, ts=1001.0)
        self.assertEqual(store.latest_reading(), (1001.0, 75))

    def test_commands(self):
        store.add_command("notify", {"text": "hi", "category": "sms"})
        [(cmd_id, kind, payload)] = store.pending_commands()
        self.assertEqual((kind, payload), ("notify", {"text": "hi", "category": "sms"}))
        store.mark_command(cmd_id, "done")
        self.assertEqual(store.pending_commands(), [])

    def test_status(self):
        self.assertEqual(store.get_status("connection", "none"), "none")
        store.set_status("connection", "authenticated")
        store.set_status("connection", "disconnected")
        self.assertEqual(store.get_status("connection"), "disconnected")


class EncodeNotificationTest(unittest.TestCase):
    def test_header_and_ascii(self):
        self.assertEqual(band_service.encode_notification(0x05, "hi"), b"\x05\x01hi")

    def test_ascii_cut_matches_old_80_char_behaviour(self):
        msg = band_service.encode_notification(0x05, "x" * 200)
        self.assertEqual(len(msg), 2 + 80)

    def test_multibyte_never_exceeds_budget_or_splits_a_char(self):
        text = "Deploy finished ✅" * 10          # ✅ is 3 UTF-8 bytes
        msg = band_service.encode_notification(0x05, text)
        body = msg[2:]
        self.assertLessEqual(len(body), band_service.MAX_NOTIFY_BYTES)
        body.decode("utf-8")                     # raises if a char was split

    def test_emoji_at_boundary_is_dropped_whole(self):
        text = "a" * 79 + "✅"
        body = band_service.encode_notification(0x00, text)[2:]
        self.assertEqual(body, b"a" * 79)

    def test_non_string_text(self):
        self.assertEqual(band_service.encode_notification(0x01, 42), b"\x01\x0142")


class ParseKeyTest(unittest.TestCase):
    def test_accepts_0x_prefix_and_case(self):
        key = "0x" + "AB" * 16
        self.assertEqual(band_service.parse_key(key), bytes([0xAB]) * 16)

    def test_rejects_wrong_length(self):
        with self.assertRaises(ValueError):
            band_service.parse_key("00" * 8)


if __name__ == "__main__":
    unittest.main()
