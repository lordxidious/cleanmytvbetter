"""Runs every e2e test (tests/e2e/*_e2e.py) one at a time and prints one RESULT line per test.

It first stops anything a stopped earlier run left behind (the app servers it started), so a run always starts
clean. Each test starts its own app server with its own data folder and the stand-in TV, and stops it at the end.

  python tests/e2e/run.py                 every test
  python tests/e2e/run.py clean remote    only the tests named"""
import os
import re
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from e2e_common import PIDS  # noqa: E402

TIMEOUT = 300                                       # seconds one test may take


def kill_leftovers():
    try:
        with open(PIDS, encoding="utf-8") as f:
            pids = [int(x) for x in f.read().split() if x.isdigit()]
    except OSError:
        pids = []
    for pid in pids:
        try:
            if os.name == "nt":
                subprocess.call(["taskkill", "/F", "/T", "/PID", str(pid)], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
            else:
                os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        os.remove(PIDS)
    except OSError:
        pass


def tests(only):
    names = sorted(n for n in os.listdir(HERE) if n.endswith("_e2e.py"))
    if only:
        names = [n for n in names if n[:-len("_e2e.py")] in only]
    return names


def main(argv):
    kill_leftovers()
    failed = 0
    for name in tests(argv):
        short = name[:-len("_e2e.py")]
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, name)], cwd=HERE, capture_output=True, text=True,
                               errors="replace", timeout=TIMEOUT)
            out = r.stdout + r.stderr
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or "") if isinstance(e.stdout, str) else ""
            out += "\nRESULT %s FAILED · TOOK LONGER THAN %d S" % (short, TIMEOUT)
            kill_leftovers()
        sys.stdout.write("\n=== %s ===\n" % short)
        sys.stdout.write("\n".join(l for l in out.splitlines() if not l.startswith("RESULT ")) + "\n")
        m = re.search(r"^RESULT \S+ (PASSED|FAILED)(?: · .*)?$", out, re.M)
        line = m.group(0) if m else "RESULT %s FAILED · NO RESULT · %s" % (short, (out.strip().splitlines() or ["NO OUTPUT"])[-1][:100])
        failed += "PASSED" not in line.split()[2]
        print(line, flush=True)
    kill_leftovers()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
