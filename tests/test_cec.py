"""Reading a streaming box's HDMI-CEC report (format from Android 14's HdmiCecNetwork and HdmiDeviceInfo)."""
import unittest

from app.cytb import cec

TV = ("mDeviceInfos:\n  CEC: logical_address: 0x00 device_type: 0 cec_version: 5 vendor_id: 32768 display_name: TV "
      "power_status: 0 physical_address: 0x0000 port_id: -1\n  Device features: record_tv_screen: ? "
      "set_osd_string: ? deck_control: ? set_audio_rate: ? arc_tx: ? arc_rx: ? set_audio_volume_level: %s \n")


class TvVolume(unittest.TestCase):
    def test_no_tv(self):
        self.assertEqual(cec.tv_volume("HDMI CEC Network\n  mDeviceInfos:\n"), "none")
        self.assertEqual(cec.tv_volume(""), "none")

    def test_tv_says_yes(self):
        self.assertEqual(cec.tv_volume(TV % "Y"), "yes")

    def test_tv_says_no_or_unknown(self):
        self.assertEqual(cec.tv_volume(TV % "N"), "unknown")
        self.assertEqual(cec.tv_volume(TV % "?"), "unknown")

    def test_only_the_device_list_counts(self):
        # The box itself appears earlier in the report; only a TV under mDeviceInfos counts.
        text = "HdmiCecLocalDevice #4:\n CEC: logical_address: 0x00 device_type: 0 \n  mDeviceInfos:\n"
        self.assertEqual(cec.tv_volume(text), "none")


if __name__ == "__main__":
    unittest.main()
