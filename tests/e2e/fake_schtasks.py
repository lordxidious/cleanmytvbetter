"""A stand-in for Windows' schtasks, for the e2e tests: it records each call next to the stand-in TV's state file
and succeeds, so the tests never add or remove a task in the PC's own Task Scheduler."""
import os
import sys


def main(argv):
    path = os.path.join(os.path.dirname(os.environ["CYTB_FAKE_STATE"]), "schtasks.log")
    with open(path, "a", encoding="utf-8") as f:
        f.write(" ".join(argv) + "\n")
    print("SUCCESS: The scheduled task was handled by the stand-in.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
