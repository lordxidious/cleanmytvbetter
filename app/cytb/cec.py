"""Whether a streaming box's TV can take volume over HDMI-CEC, from the box's own report (dumpsys hdmi_control).

Format, from Android 14's HdmiCecNetwork.dump and HdmiDeviceInfo/DeviceFeatures.toString: after "mDeviceInfos:", one
line per device the box sees, "CEC: logical_address: 0x00 device_type: 0 ...", then a line "Device features: ...
set_audio_volume_level: Y|N|?". The TV is logical address 0x00, device type 0.

  "none"    the box sees no TV over HDMI-CEC (or CEC is off): volume cannot reach the TV
  "yes"     the TV says it takes volume commands (set_audio_volume_level: Y)
  "unknown" anything else (N only means the newer command, older volume keys may still work): ask once"""
import re

TV_LINE = re.compile(r"CEC: logical_address: 0x00 device_type: 0 ")
SAVL = re.compile(r"set_audio_volume_level: ([YN?])")


def tv_volume(report):
    text = report or ""
    i = text.find("mDeviceInfos:")
    devices = text[i:] if i >= 0 else ""
    m = TV_LINE.search(devices)
    if not m:
        return "none"
    after = devices[m.end():].split("\n")
    features = after[1] if len(after) > 1 else ""
    f = SAVL.search(features)
    return "yes" if f and f.group(1) == "Y" else "unknown"
