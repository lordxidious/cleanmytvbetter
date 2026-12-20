"""Edge cases of the HDMI-CEC report reader, plus fuzzing: tv_volume never raises and only answers its three words."""
import unittest

from hypothesis import HealthCheck, given, settings, strategies as st

from app.cytb import cec

LINE = "CEC: logical_address: 0x00 device_type: 0 "


# mutmut reruns tests in one process with new TestCase objects; the fuzz tests keep no state between runs.
ONE_RUNNER = [HealthCheck.differing_executors]

class Edges(unittest.TestCase):
    def test_none_report(self):
        self.assertEqual(cec.tv_volume(None), "none")

    def test_first_device_list_counts(self):
        text = "mDeviceInfos:\n  %s\n  Device features: set_audio_volume_level: Y\nmDeviceInfos:\n" % LINE
        self.assertEqual(cec.tv_volume(text), "yes")

    def test_tv_line_last_without_newline(self):
        self.assertEqual(cec.tv_volume("mDeviceInfos:\n  " + LINE), "unknown")

    def test_features_last_without_newline(self):
        text = "mDeviceInfos:\n  %s\n  Device features: set_audio_volume_level: Y" % LINE
        self.assertEqual(cec.tv_volume(text), "yes")

    def test_features_must_be_next_line(self):
        text = "mDeviceInfos:\n  %s\n  other\n  Device features: set_audio_volume_level: Y\n" % LINE
        self.assertEqual(cec.tv_volume(text), "unknown")

    def test_flag_on_tv_line_itself_ignored(self):
        text = "mDeviceInfos:\n  %sset_audio_volume_level: Y\n  x\n" % LINE
        self.assertEqual(cec.tv_volume(text), "unknown")

    def test_other_device_not_tv(self):
        text = "mDeviceInfos:\n  CEC: logical_address: 0x04 device_type: 4 \n  set_audio_volume_level: Y\n"
        self.assertEqual(cec.tv_volume(text), "none")

    def test_lowercase_y_is_not_yes(self):
        text = "mDeviceInfos:\n  %s\n  set_audio_volume_level: y\n" % LINE
        self.assertEqual(cec.tv_volume(text), "unknown")


class Fuzz(unittest.TestCase):
    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.one_of(st.none(), st.text()))
    def test_any_text_gives_one_of_three(self, text):
        self.assertIn(cec.tv_volume(text), ("none", "yes", "unknown"))

    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.text(alphabet="mDeviceInfosCEC 0x\n", max_size=40), st.sampled_from("YN?"))
    def test_tv_with_flag(self, junk, flag):
        text = junk + "mDeviceInfos:\n " + LINE + "\n set_audio_volume_level: " + flag
        self.assertEqual(cec.tv_volume(text), "yes" if flag == "Y" else "unknown")

    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.text(max_size=80).filter(lambda t: "mDeviceInfos:" not in t))
    def test_no_device_list_is_none(self, text):
        self.assertEqual(cec.tv_volume(text), "none")


if __name__ == "__main__":
    unittest.main()
