
# Every test writes only to a scratch folder, never to the PC's real app data: the app's data folder
# (%LOCALAPPDATA%\CleanYourTVBetter on Windows, ~/.cleanyourtvbetter elsewhere) is pointed at a fresh temp folder
# before any test module loads the app. tests/test_scratch.py checks it.
import os as _os
import tempfile as _tempfile

SCRATCH = _tempfile.mkdtemp(prefix="cytb-unit-")
_os.environ["LOCALAPPDATA"] = SCRATCH
_os.environ["HOME"] = SCRATCH
_os.environ["USERPROFILE"] = SCRATCH
