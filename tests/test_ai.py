import io
import string
import subprocess
import unittest
from unittest import mock

from hypothesis import HealthCheck, given, settings, strategies as st

from app.cytb import ai

# fixed seed, no deadline; mutmut calls each test from more than one runner, which is harmless here
FUZZ = settings(derandomize=True, deadline=None, suppress_health_check=[HealthCheck.differing_executors])


def which_map(found):
    return lambda name: found.get(name)


class Helpers(unittest.TestCase):
    def test_table(self):
        self.assertEqual(ai.HELPERS, {
            "claude": {"name": "Claude Code", "exe": "claude"},
            "codex": {"name": "Codex CLI", "exe": "codex"},
            "opencode": {"name": "OpenCode", "exe": "opencode"},
            "local": {"name": "Local Model", "exe": "opencode"},
        })


class Command(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ai.shutil, "which", side_effect=which_map({}))
        self.which = p.start()
        self.addCleanup(p.stop)

    def test_claude(self):
        self.assertEqual(ai.command("claude", "do it"),
                         ["claude", "-p", "do it", "--allowedTools", "Bash(adb *),Read", "--output-format", "text"])
        self.which.assert_called_with("claude")

    def test_claude_full_path(self):
        self.which.side_effect = which_map({"claude": "/x/claude"})
        self.assertEqual(ai.command("claude", "p")[0], "/x/claude")

    def test_codex(self):
        self.assertEqual(ai.command("codex", "go"), ["codex", "exec", "--sandbox", "danger-full-access", "go"])

    def test_codex_full_path(self):
        self.which.side_effect = which_map({"codex": "/b/codex"})
        self.assertEqual(ai.command("codex", "go")[0], "/b/codex")

    def test_opencode(self):
        self.assertEqual(ai.command("opencode", "go"), ["opencode", "run", "go"])

    def test_local(self):
        self.assertEqual(ai.command("local", "go", "llama3"), ["opencode", "run", "--model", "ollama/llama3", "go"])

    def test_local_uses_opencode_path(self):
        self.which.side_effect = which_map({"opencode": "/o/opencode"})
        self.assertEqual(ai.command("local", "go", "m")[0], "/o/opencode")

    def test_local_needs_model(self):
        with self.assertRaises(ValueError) as cm:
            ai.command("local", "go")
        self.assertEqual(str(cm.exception), "choose a local model first")

    def test_local_empty_model(self):
        with self.assertRaises(ValueError):
            ai.command("local", "go", "")

    def test_unknown_in_table_raises(self):
        with mock.patch.dict(ai.HELPERS, {"other": {"name": "O", "exe": "o"}}):
            with self.assertRaises(ValueError) as cm:
                ai.command("other", "go")
        self.assertEqual(str(cm.exception), "unknown helper: other")

    def test_unknown_not_in_table(self):
        with self.assertRaises(KeyError):
            ai.command("nope", "go")

    @settings(FUZZ, max_examples=100)
    @given(st.text(), st.text(alphabet=string.ascii_letters + string.digits + ":.-", min_size=1))
    def test_prompt_passed_as_one_argument(self, prompt, model):
        for h in ("claude", "codex", "opencode"):
            self.assertEqual(ai.command(h, prompt)[-1 if h != "claude" else 2], prompt)
        self.assertEqual(ai.command("local", prompt, model)[-2:], ["ollama/" + model, prompt])


class Installed(unittest.TestCase):
    def test_found(self):
        with mock.patch.object(ai.shutil, "which", side_effect=which_map({"codex": "/c"})) as w:
            self.assertIs(ai.installed("codex"), True)
            w.assert_called_with("codex")

    def test_missing(self):
        with mock.patch.object(ai.shutil, "which", return_value=None):
            self.assertIs(ai.installed("claude"), False)

    def test_local_checks_opencode(self):
        with mock.patch.object(ai.shutil, "which", side_effect=which_map({"opencode": "/o"})):
            self.assertIs(ai.installed("local"), True)


class FakeProc:
    def __init__(self, lines, code=0):
        self.stdout = io.BytesIO(b"".join(lines))
        self.code = code

    def wait(self):
        return self.code


class SpyBytes(bytes):
    codecs = []

    def decode(self, *args):
        SpyBytes.codecs.append(args)
        return bytes(self).decode(*args)


class Run(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ai.shutil, "which", return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def _run(self, lines, code=0, **kw):
        got = []
        with mock.patch.object(ai.subprocess, "Popen", return_value=FakeProc(lines, code)) as popen:
            rc = ai.run("opencode", "hi", "/work", got.append, **kw)
        return rc, got, popen

    def test_popen_arguments(self):
        rc, got, popen = self._run([], env={"A": "1"})
        popen.assert_called_once_with(["opencode", "run", "hi"], cwd="/work", stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=0,
                                      env={"A": "1"})

    def test_default_env_none(self):
        rc, got, popen = self._run([])
        self.assertIsNone(popen.call_args.kwargs["env"])

    def test_no_window_flag_used_when_present(self):
        with mock.patch.object(ai.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            rc, got, popen = self._run([])
        self.assertEqual(popen.call_args.kwargs["creationflags"], 0x08000000)

    def test_local_model_passed(self):
        got = []
        with mock.patch.object(ai.subprocess, "Popen", return_value=FakeProc([])) as popen:
            ai.run("local", "hi", "/w", got.append, local_model="m1")
        self.assertEqual(popen.call_args.args[0], ["opencode", "run", "--model", "ollama/m1", "hi"])

    def test_local_default_model_refused(self):
        with mock.patch.object(ai.subprocess, "Popen") as popen:
            with self.assertRaises(ValueError):
                ai.run("local", "hi", "/w", print)
        popen.assert_not_called()

    def test_lines_streamed_and_code_returned(self):
        rc, got, _ = self._run([b"  one\r\n", b"two  \n", "caf\u00e9\n".encode("utf-8"), b"bad\xff\n"], code=7)
        self.assertEqual(rc, 7)
        self.assertEqual(got, ["  one", "two", "caf\u00e9", "bad\ufffd"])

    def test_codec_named_exactly(self):
        SpyBytes.codecs = []
        proc = FakeProc([])
        proc.stdout = [SpyBytes(b"x\n")]
        got = []
        with mock.patch.object(ai.subprocess, "Popen", return_value=proc):
            ai.run("opencode", "hi", "/w", got.append)
        self.assertEqual(got, ["x"])
        self.assertEqual(SpyBytes.codecs, [("utf-8", "replace")])


class PromptFor(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(
            ai.prompt_for("Sony", "X90", "1.2.3.4:5555", {"b.b", "a.a"}),
            "Read PROMPT.md in this folder and follow it for my TV, a Sony X90 at 1.2.3.4:5555, already connected and "
            "authorized over adb (adb -s 1.2.3.4:5555). Use the adb command. Only disable packages with pm "
            "disable-user --user 0, never uninstall. Never disable these: a.a, b.b. Write the final list of packages "
            "you disabled to cytb-result.txt, one per line.")

    @settings(FUZZ, max_examples=100)
    @given(st.text(), st.text(), st.text(), st.sets(st.text(min_size=1)))
    def test_fuzz_contains_inputs(self, brand, model, target, keep):
        p = ai.prompt_for(brand, model, target, keep)
        self.assertIn("a %s %s at %s," % (brand, model, target), p)
        self.assertIn("(adb -s %s)" % target, p)
        self.assertIn("Never disable these: %s. Write" % ", ".join(sorted(keep)), p)


if __name__ == "__main__":
    unittest.main()
