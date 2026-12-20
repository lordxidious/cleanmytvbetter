import io
import json
import os
import stat
import subprocess
import tempfile
import types
import unittest
import urllib.request
import zipfile
from unittest import mock

from hypothesis import HealthCheck, given, settings, strategies as st

from app.cytb import fastdl, paths, tools_setup as ts

# fixed seed, no deadline; mutmut calls each test from more than one runner, which is harmless here
FUZZ = settings(derandomize=True, deadline=None, suppress_health_check=[HealthCheck.differing_executors])


def fake_sys(platform):
    return mock.patch.object(ts, "sys", types.SimpleNamespace(platform=platform))


def done(rc=0, out=b"", err=b""):
    return types.SimpleNamespace(returncode=rc, stdout=out, stderr=err)


class SpyBytes(bytes):
    """Bytes that record the codec decode() is given."""
    codecs = []

    def __add__(self, other):
        return SpyBytes(bytes(self) + bytes(other))

    def decode(self, *args):
        SpyBytes.codecs.append(args)
        return bytes(self).decode(*args)


def spy_request():
    return mock.patch.object(urllib.request, "Request", wraps=urllib.request.Request)


class Scratch(unittest.TestCase):
    """Data folder, HOME and environment pointed at a fresh temp folder for each test."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="cytb-ts-")
        self.data = os.path.join(self.dir, "data")
        os.makedirs(self.data)
        for p in (mock.patch.object(paths, "data_dir", return_value=self.data),
                  mock.patch.dict(os.environ, {"HOME": self.dir})):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("CYTB_ADB", None)

    def touch(self, *parts, data=b""):
        p = os.path.join(*parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p


class Constants(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(ts.ADB_URL % "linux", "https://dl.google.com/android/repository/platform-tools-latest-linux.zip")
        self.assertEqual(ts.GIT_API, "https://api.github.com/repos/git-for-windows/git/releases/latest")
        self.assertEqual(ts.LISTS_REPO, "https://github.com/Gathin23/cleanyourtv")
        self.assertEqual(ts.CLAUDE_BASE, "https://downloads.claude.ai/claude-code-releases")
        self.assertEqual(ts.NO_WINDOW, getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Run(unittest.TestCase):
    def test_arguments_and_defaults(self):
        with mock.patch.object(ts.subprocess, "run", return_value=done(0, b"out", b"err")) as r:
            self.assertEqual(ts._run(["a", "b"]), (0, "outerr"))
        r.assert_called_once_with(["a", "b"], cwd=None, capture_output=True, timeout=600,
                                  creationflags=ts.NO_WINDOW)

    def test_cwd_and_timeout_passed(self):
        with mock.patch.object(ts.subprocess, "run", return_value=done(3)) as r:
            self.assertEqual(ts._run(["x"], cwd="/w", timeout=7), (3, ""))
        self.assertEqual(r.call_args.kwargs["cwd"], "/w")
        self.assertEqual(r.call_args.kwargs["timeout"], 7)

    def test_no_window_flag(self):
        with mock.patch.object(ts, "NO_WINDOW", 0x08000000), \
                mock.patch.object(ts.subprocess, "run", return_value=done()) as r:
            ts._run(["x"])
        self.assertEqual(r.call_args.kwargs["creationflags"], 0x08000000)

    def test_decodes_utf8_and_replaces_bad_bytes(self):
        with mock.patch.object(ts.subprocess, "run", return_value=done(0, "caf\u00e9".encode(), b"\xff")):
            self.assertEqual(ts._run(["x"]), (0, "caf\u00e9\ufffd"))

    def test_codec_named_exactly(self):
        SpyBytes.codecs = []
        with mock.patch.object(ts.subprocess, "run", return_value=done(0, SpyBytes(b"a"), b"b")):
            self.assertEqual(ts._run(["x"]), (0, "ab"))
        self.assertEqual(SpyBytes.codecs, [("utf-8", "replace")])

    def test_os_error(self):
        with mock.patch.object(ts.subprocess, "run", side_effect=FileNotFoundError("no such exe")):
            self.assertEqual(ts._run(["x"]), (1, "no such exe"))

    def test_timeout(self):
        e = subprocess.TimeoutExpired(["x"], 5)
        with mock.patch.object(ts.subprocess, "run", side_effect=e):
            self.assertEqual(ts._run(["x"]), (1, str(e)))

    def test_other_errors_raise(self):
        with mock.patch.object(ts.subprocess, "run", side_effect=ValueError("v")):
            with self.assertRaises(ValueError):
                ts._run(["x"])


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class Json(unittest.TestCase):
    def test_request(self):
        with mock.patch.object(ts.urllib.request, "urlopen",
                               return_value=FakeResponse(json.dumps({"k": "\u00e9"}).encode("utf-8"))) as u:
            self.assertEqual(ts._json("https://x/y"), {"k": "\u00e9"})
        req = u.call_args.args[0]
        self.assertIsInstance(req, urllib.request.Request)
        self.assertEqual(req.full_url, "https://x/y")
        self.assertEqual(req.header_items(), [("User-agent", "CleanYourTVBetter")])
        self.assertEqual(u.call_args.kwargs, {"timeout": 30})

    def test_header_name_exact(self):
        with spy_request() as rq, \
                mock.patch.object(ts.urllib.request, "urlopen", return_value=FakeResponse(b"1")):
            ts._json("https://x")
        rq.assert_called_once_with("https://x", headers={"User-Agent": "CleanYourTVBetter"})

    def test_codec_named_exactly(self):
        SpyBytes.codecs = []

        class R(FakeResponse):
            def read(self):
                return SpyBytes(super().read())
        with mock.patch.object(ts.urllib.request, "urlopen", return_value=R(b"[1]")):
            self.assertEqual(ts._json("https://x"), [1])
        self.assertEqual(SpyBytes.codecs, [("utf-8",)])

    def test_utf8_bytes(self):
        with mock.patch.object(ts.urllib.request, "urlopen", return_value=FakeResponse('"caf\u00e9"'.encode("utf-8"))):
            self.assertEqual(ts._json("https://u"), "caf\u00e9")


class AdbPath(Scratch):
    def test_stand_in_used_when_file(self):
        f = self.touch(self.dir, "fakeadb")
        os.environ["CYTB_ADB"] = f
        self.assertEqual(ts.adb_path(), f)

    def test_stand_in_ignored_when_missing(self):
        os.environ["CYTB_ADB"] = os.path.join(self.dir, "nope")
        with mock.patch.object(ts.shutil, "which", return_value="/usr/bin/adb") as w:
            self.assertEqual(ts.adb_path(), "/usr/bin/adb")
        w.assert_called_once_with("adb")

    def test_stand_in_empty_ignored(self):
        os.environ["CYTB_ADB"] = ""
        with mock.patch.object(ts.shutil, "which", return_value=None):
            self.assertIsNone(ts.adb_path())

    def test_platform_tools_linux(self):
        f = self.touch(self.data, "platform-tools", "adb")
        with fake_sys("linux"), mock.patch.object(ts.shutil, "which", return_value="/w"):
            self.assertEqual(ts.adb_path(), f)

    def test_platform_tools_windows(self):
        f = self.touch(self.data, "platform-tools", "adb.exe")
        self.touch(self.data, "platform-tools", "adb")
        with fake_sys("win32"):
            self.assertEqual(ts.adb_path(), f)

    def test_windows_ignores_adb_without_exe(self):
        self.touch(self.data, "platform-tools", "adb")
        with fake_sys("win32"), mock.patch.object(ts.shutil, "which", return_value=None):
            self.assertIsNone(ts.adb_path())

    def test_falls_back_to_path(self):
        with mock.patch.object(ts.shutil, "which", return_value="/usr/bin/adb"):
            self.assertEqual(ts.adb_path(), "/usr/bin/adb")


class GitClaudePaths(Scratch):
    def test_git_path(self):
        with mock.patch.object(ts.shutil, "which", return_value="/g") as w:
            self.assertEqual(ts.git_path(), "/g")
        w.assert_called_once_with("git")

    def test_claude_on_path(self):
        with mock.patch.object(ts.shutil, "which", return_value="/c") as w:
            self.assertEqual(ts.claude_path(), "/c")
        w.assert_called_once_with("claude")

    def test_claude_local_bin_linux(self):
        f = self.touch(self.dir, ".local", "bin", "claude")
        with fake_sys("linux"), mock.patch.object(ts.shutil, "which", return_value=None):
            self.assertEqual(ts.claude_path(), f)

    def test_claude_local_bin_windows(self):
        f = self.touch(self.dir, ".local", "bin", "claude.exe")
        self.touch(self.dir, ".local", "bin", "claude")
        with fake_sys("win32"), mock.patch.object(ts.shutil, "which", return_value=None):
            self.assertEqual(ts.claude_path(), f)

    def test_claude_windows_needs_exe(self):
        self.touch(self.dir, ".local", "bin", "claude")
        with fake_sys("win32"), mock.patch.object(ts.shutil, "which", return_value=None):
            self.assertIsNone(ts.claude_path())

    def test_claude_missing(self):
        with fake_sys("linux"), mock.patch.object(ts.shutil, "which", return_value=None):
            self.assertIsNone(ts.claude_path())

    def test_lists_dir(self):
        self.assertEqual(ts.lists_dir(), os.path.join(self.data, "cleanyourtv"))


class AdbVersion(unittest.TestCase):
    def ver(self, rc, out):
        calls = []

        def run(args, timeout=None):
            calls.append((args, timeout))
            return rc, out
        with mock.patch.object(ts, "_run", run):
            v = ts.adb_version("/p/adb")
        self.assertEqual(calls, [(["/p/adb", "version"], 20)])
        return v

    def test_second_line(self):
        out = "Android Debug Bridge version 1.0.41\nVersion 36.0.0-13206524\n"
        self.assertEqual(self.ver(0, out), "36.0.0")

    def test_single_number(self):
        self.assertEqual(self.ver(0, "x\nVersion 7\n"), "7")

    def test_first_line(self):
        self.assertEqual(self.ver(0, "Version 1.2 rest"), "1.2")

    def test_not_at_line_start(self):
        self.assertEqual(self.ver(0, "x Version 36.0.0\n"), "")

    def test_lowercase_not_matched(self):
        self.assertEqual(self.ver(0, "version 36.0.0\n"), "")

    def test_failed_run(self):
        self.assertEqual(self.ver(1, "Version 36.0.0\n"), "")

    def test_no_version(self):
        self.assertEqual(self.ver(0, "garbage"), "")

    @settings(FUZZ, max_examples=200)
    @given(st.lists(st.integers(0, 999), min_size=1, max_size=5), st.text(alphabet="-abc ", max_size=10))
    def test_fuzz_versions(self, parts, tail):
        v = ".".join(map(str, parts))
        self.assertEqual(self.ver(0, "Android Debug Bridge version 1.0.41\nVersion %s%s\n" % (v, tail)), v)

    @settings(FUZZ, max_examples=200)
    @given(st.text())
    def test_fuzz_any_output(self, out):
        v = self.ver(0, out)
        self.assertIsInstance(v, str)
        if v:
            self.assertIn("Version " + v, out)


class Status(Scratch):
    def run_map(self, answers):
        calls = []

        def run(args, timeout=None):
            calls.append((args, timeout))
            return answers.get(args[-1], (1, ""))
        self.calls = calls
        return mock.patch.object(ts, "_run", run)

    def test_all_installed(self):
        for i in range(3):
            self.touch(ts.lists_dir(), "examples", "m%d" % i, "debloat.txt")
        with mock.patch.object(ts, "adb_path", return_value="/adb"), \
                mock.patch.object(ts, "git_path", return_value="/git"), \
                mock.patch.object(ts, "claude_path", return_value="/claude"), \
                self.run_map({"version": (0, "x\nVersion 36.0.0\n"),
                              "--version": (0, "  git version 2.47.1.windows.1\nsecond\n")}):
            s = ts.status()
        self.assertEqual(s, {
            "adb": {"installed": True, "version": "36.0.0"},
            "git": {"installed": True, "version": "2.47.1.windows.1"},
            "lists": {"installed": True, "models": 3},
            "claude": {"installed": True},
        })
        self.assertIn((["/git", "--version"], 20), self.calls)
        self.assertIn((["/adb", "version"], 20), self.calls)

    def test_nothing_installed(self):
        with mock.patch.object(ts, "adb_path", return_value=None), \
                mock.patch.object(ts, "git_path", return_value=None), \
                mock.patch.object(ts, "claude_path", return_value=None), \
                self.run_map({}):
            s = ts.status()
        self.assertEqual(s, {
            "adb": {"installed": False, "version": ""},
            "git": {"installed": False, "version": ""},
            "lists": {"installed": False, "models": 0},
            "claude": {"installed": False},
        })
        self.assertEqual(self.calls, [])

    def test_lists_need_examples_folder(self):
        os.makedirs(ts.lists_dir())
        with mock.patch.object(ts, "adb_path", return_value=None), \
                mock.patch.object(ts, "git_path", return_value=None), \
                mock.patch.object(ts, "claude_path", return_value=None):
            self.assertEqual(ts.status()["lists"], {"installed": False, "models": 0})

    def test_git_version_failed_or_blank(self):
        for answer in ((1, "git version 2\n"), (0, "  \n ")):
            with mock.patch.object(ts, "adb_path", return_value=None), \
                    mock.patch.object(ts, "git_path", return_value="/git"), \
                    mock.patch.object(ts, "claude_path", return_value=None), \
                    self.run_map({"--version": answer}):
                self.assertEqual(ts.status()["git"], {"installed": True, "version": ""})


def make_zip(names):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in names:
            z.writestr(n, b"data:" + n.encode())
    return buf.getvalue()


class FakeDownload:
    def __init__(self, data=b"exe"):
        self.data, self.calls = data, []

    def __call__(self, url, out_path, **kw):
        self.calls.append((url, out_path, kw))
        with open(out_path, "wb") as f:
            f.write(self.data)


class InstallAdb(Scratch):
    def install(self, platform, names=("platform-tools/adb", "platform-tools/adb.exe")):
        dl = FakeDownload(make_zip(names))
        self.dl = dl
        prog = object()
        self.prog = prog
        with fake_sys(platform), mock.patch.object(fastdl, "download", dl):
            return ts.install_adb(prog)

    def zip_path(self):
        return os.path.join(self.data, "downloads", "platform-tools.zip")

    def test_linux(self):
        p = self.install("linux")
        self.assertEqual(p, os.path.join(self.data, "platform-tools", "adb"))
        self.assertEqual(self.dl.calls, [(ts.ADB_URL % "linux", self.zip_path(), {"progress": self.prog})])
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o755)
        self.assertFalse(os.path.exists(self.zip_path()))
        with open(p, "rb") as f:
            self.assertEqual(f.read(), b"data:platform-tools/adb")

    def test_windows(self):
        with mock.patch.object(ts.os, "chmod") as ch:
            p = self.install("win32")
        ch.assert_not_called()
        self.assertEqual(p, os.path.join(self.data, "platform-tools", "adb.exe"))
        self.assertEqual(self.dl.calls[0][0], ts.ADB_URL % "windows")

    def test_mac(self):
        self.install("darwin")
        self.assertEqual(self.dl.calls[0][0], ts.ADB_URL % "darwin")

    def test_other_unix(self):
        self.install("freebsd")
        self.assertEqual(self.dl.calls[0][0], ts.ADB_URL % "linux")

    def test_name_with_dots_inside_is_fine(self):
        p = self.install("linux", ["platform-tools/adb", "platform-tools/a..b/c", "x...y"])
        self.assertTrue(os.path.isfile(os.path.join(self.data, "platform-tools", "a..b", "c")))
        self.assertTrue(p)

    def unsafe(self, name):
        with self.assertRaises(IOError) as cm:
            self.install("linux", ["platform-tools/adb", name])
        self.assertEqual(str(cm.exception), "unsafe path in the ADB zip: " + name)
        self.assertFalse(os.path.exists(os.path.join(self.data, "platform-tools")))

    def test_unsafe_absolute(self):
        self.unsafe("/etc/x")

    def test_unsafe_parent(self):
        self.unsafe("../x")

    def test_unsafe_parent_inside(self):
        self.unsafe("a/../../x")

    def test_unsafe_parent_backslash(self):
        self.unsafe("a\\..\\..\\x")

    def test_unsafe_parent_last(self):
        self.unsafe("a/..")

    @settings(FUZZ, max_examples=60)
    @given(st.lists(st.sampled_from(["a", "..", ".", "b.c", "...", ""]), min_size=1, max_size=4),
           st.sampled_from(["/", "\\"]))
    def test_fuzz_parent_parts_refused(self, parts, sep):
        name = "platform-tools" + sep + sep.join(parts) + "z"
        bad = ".." in name.replace("\\", "/").split("/")
        try:
            self.install("linux", ["platform-tools/adb", name])
            self.assertFalse(bad)
        except IOError as e:
            self.assertTrue(bad, str(e))


class InstallGit(Scratch):
    ASSET = {"name": "Git-2.47.1-64-bit.exe", "browser_download_url": "https://dl/Git.exe",
             "digest": "sha256:abc123"}

    def setUp(self):
        super().setUp()
        self.env = {k: os.environ.get(k) for k in ("ProgramFiles", "ProgramW6432", "PATH")}
        os.environ.pop("ProgramFiles", None)
        os.environ.pop("ProgramW6432", None)
        os.environ["PATH"] = "/bin"
        self.cwd = os.getcwd()
        self.addCleanup(os.chdir, self.cwd)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def install(self, rel, git=("/git", "/git"), rc=0):
        self.dl = FakeDownload()
        self.runs = []

        def run(args, timeout=None):
            self.runs.append((args, timeout))
            return rc, "out"
        self.prog = object()
        with fake_sys("win32"), mock.patch.object(fastdl, "download", self.dl), \
                mock.patch.object(ts, "_json", return_value=rel) as j, \
                mock.patch.object(ts, "_run", run), \
                mock.patch.object(ts, "git_path", side_effect=list(git)):
            try:
                return ts.install_git(self.prog)
            finally:
                self.json = j

    def test_needs_windows(self):
        with fake_sys("linux"), mock.patch.object(ts, "_json") as j:
            with self.assertRaises(RuntimeError) as cm:
                ts.install_git(None)
        self.assertEqual(str(cm.exception), "Install Git with your system's package manager.")
        j.assert_not_called()

    def test_happy_path(self):
        rel = {"assets": [{"name": "Git-2.47.1-32-bit.exe"}, {"name": "PortableGit-2.47.1-64-bit.exe"},
                          dict(self.ASSET), {"name": "Git-other-64-bit.exe"}]}
        self.assertEqual(self.install(rel, git=("/git", "/git2")), "/git2")
        self.json.assert_called_once_with(ts.GIT_API)
        exe = os.path.join(self.data, "downloads", "Git-2.47.1-64-bit.exe")
        self.assertEqual(self.dl.calls, [("https://dl/Git.exe", exe, {"sha256": "abc123", "progress": self.prog})])
        self.assertEqual(self.runs, [([exe, "/VERYSILENT", "/NORESTART", "/NOCANCEL", "/SP-", "/SUPPRESSMSGBOXES"], 900)])
        self.assertFalse(os.path.exists(exe))
        self.assertEqual(os.environ["PATH"], "/bin")

    def test_no_assets_key(self):
        with self.assertRaises(RuntimeError) as cm:
            self.install({})
        self.assertEqual(str(cm.exception), "Could not find the 64-bit Git installer.")

    def test_no_matching_asset(self):
        for name in ("Git-2-32-bit.exe", "MinGit-2-64-bit.exe", "Git-2-64-bit.zip", "git-2-64-bit.exe"):
            with self.assertRaises(RuntimeError):
                self.install({"assets": [{"name": name}]})
            self.assertEqual(self.dl.calls, [])

    def sha_for(self, digest):
        a = dict(self.ASSET)
        if digest is ...:
            del a["digest"]
        else:
            a["digest"] = digest
        self.install({"assets": [a]})
        return self.dl.calls[0][2]["sha256"]

    def test_digest_missing(self):
        self.assertIsNone(self.sha_for(...))

    def test_digest_none(self):
        self.assertIsNone(self.sha_for(None))

    def test_digest_other_kind(self):
        self.assertIsNone(self.sha_for("md5:abc"))

    def test_digest_last_sha256_part(self):
        self.assertEqual(self.sha_for("sha256:aa sha256:bb"), "bb")

    def test_digest_sha256(self):
        self.assertEqual(self.sha_for("sha256:ff00"), "ff00")

    def test_git_not_found_after(self):
        with self.assertRaises(RuntimeError) as cm:
            self.install({"assets": [dict(self.ASSET)]}, git=(None,), rc=5)
        self.assertEqual(str(cm.exception), "Git did not install (exit code 5).")

    def git_cmd(self, base):
        cmd = os.path.join(base, "Git", "cmd")
        self.touch(cmd, "git.exe")
        return cmd

    def test_program_files_added_to_path(self):
        cmd = self.git_cmd(os.path.join(self.dir, "pf"))
        os.environ["ProgramFiles"] = os.path.join(self.dir, "pf")
        self.install({"assets": [dict(self.ASSET)]})
        self.assertEqual(os.environ["PATH"], "/bin" + os.pathsep + cmd)

    def test_program_w6432_added_to_path(self):
        cmd = self.git_cmd(os.path.join(self.dir, "pw"))
        os.environ["ProgramW6432"] = os.path.join(self.dir, "pw")
        self.install({"assets": [dict(self.ASSET)]})
        self.assertEqual(os.environ["PATH"], "/bin" + os.pathsep + cmd)

    def test_both_added_once_each(self):
        c1 = self.git_cmd(os.path.join(self.dir, "pf"))
        c2 = self.git_cmd(os.path.join(self.dir, "pw"))
        os.environ["ProgramFiles"] = os.path.join(self.dir, "pf")
        os.environ["ProgramW6432"] = os.path.join(self.dir, "pw")
        self.install({"assets": [dict(self.ASSET)]})
        self.assertEqual(os.environ["PATH"], os.pathsep.join(["/bin", c1, c2]))

    def test_same_dir_added_once(self):
        c1 = self.git_cmd(os.path.join(self.dir, "pf"))
        os.environ["ProgramFiles"] = os.environ["ProgramW6432"] = os.path.join(self.dir, "pf")
        self.install({"assets": [dict(self.ASSET)]})
        self.assertEqual(os.environ["PATH"], "/bin" + os.pathsep + c1)

    def test_already_on_path_not_added(self):
        cmd = self.git_cmd(os.path.join(self.dir, "pf"))
        os.environ["ProgramFiles"] = os.path.join(self.dir, "pf")
        os.environ["PATH"] = cmd
        self.install({"assets": [dict(self.ASSET)]})
        self.assertEqual(os.environ["PATH"], cmd)

    def test_no_git_exe_not_added(self):
        os.makedirs(os.path.join(self.dir, "pf", "Git", "cmd"))
        os.environ["ProgramFiles"] = os.path.join(self.dir, "pf")
        self.install({"assets": [dict(self.ASSET)]})
        self.assertEqual(os.environ["PATH"], "/bin")

    def test_unset_program_files_means_empty_base(self):
        # with both unset the base is "", so a Git\cmd folder in the current folder is found
        os.chdir(self.dir)
        self.touch(self.dir, "Git", "cmd", "git.exe")
        self.install({"assets": [dict(self.ASSET)]})
        rel = os.path.join("Git", "cmd")
        self.assertEqual(os.environ["PATH"], "/bin" + os.pathsep + rel)

    def test_unset_program_files_only(self):
        os.chdir(self.dir)
        self.touch(self.dir, "Git", "cmd", "git.exe")
        os.environ["ProgramW6432"] = os.path.join(self.dir, "empty")
        self.install({"assets": [dict(self.ASSET)]})
        self.assertEqual(os.environ["PATH"], "/bin" + os.pathsep + os.path.join("Git", "cmd"))

    def test_unset_program_w6432_only(self):
        os.chdir(self.dir)
        self.touch(self.dir, "Git", "cmd", "git.exe")
        os.environ["ProgramFiles"] = os.path.join(self.dir, "empty")
        self.install({"assets": [dict(self.ASSET)]})
        self.assertEqual(os.environ["PATH"], "/bin" + os.pathsep + os.path.join("Git", "cmd"))

    def test_path_checked_by_entry(self):
        cmd = self.git_cmd(os.path.join(self.dir, "pf"))
        os.environ["ProgramFiles"] = os.path.join(self.dir, "pf")
        os.environ["PATH"] = cmd + "-old"
        self.install({"assets": [dict(self.ASSET)]})
        self.assertEqual(os.environ["PATH"], cmd + "-old" + os.pathsep + cmd)

    def test_unset_path(self):
        cmd = self.git_cmd(os.path.join(self.dir, "pf"))
        os.environ["ProgramFiles"] = os.path.join(self.dir, "pf")
        del os.environ["PATH"]
        self.install({"assets": [dict(self.ASSET)]})
        self.assertEqual(os.environ["PATH"], os.pathsep + cmd)


class UpdateLists(Scratch):
    def update(self, git="/git", rc=0, out=""):
        self.runs = []

        def run(*args, **kw):
            self.runs.append((args, kw))
            return rc, out
        with mock.patch.object(ts, "git_path", return_value=git), mock.patch.object(ts, "_run", run):
            return ts.update_lists()

    def test_no_git(self):
        with self.assertRaises(RuntimeError) as cm:
            self.update(git=None)
        self.assertEqual(str(cm.exception), "Git is not installed.")
        self.assertEqual(self.runs, [])

    def test_clone_first_time(self):
        self.touch(ts.lists_dir(), "examples", "m1", "debloat.txt")
        self.assertEqual(self.update(), 1)
        d = ts.lists_dir()
        self.assertEqual(self.runs, [((["/git", "clone", "--depth", "1", "-q", ts.LISTS_REPO, d],), {})])

    def test_pull_after(self):
        os.makedirs(os.path.join(ts.lists_dir(), ".git"))
        self.assertEqual(self.update(), 0)
        d = ts.lists_dir()
        self.assertEqual(self.runs, [((["/git", "-C", d, "pull", "--ff-only", "-q"],), {})])

    def test_failure_keeps_last_200(self):
        out = "  " + "a" * 10 + "b" * 200 + "\n"
        with self.assertRaises(RuntimeError) as cm:
            self.update(rc=128, out=out)
        self.assertEqual(str(cm.exception), "Could not get the tested lists: " + "b" * 200)

    def test_failure_short(self):
        with self.assertRaises(RuntimeError) as cm:
            self.update(rc=1, out=" fatal: no network \n")
        self.assertEqual(str(cm.exception), "Could not get the tested lists: fatal: no network")


class ModelCount(Scratch):
    def test_no_folder(self):
        self.assertEqual(ts.model_count(), 0)

    def test_counts_only_folders_with_debloat(self):
        ex = os.path.join(ts.lists_dir(), "examples")
        self.touch(ex, "a", "debloat.txt")
        self.touch(ex, "b", "debloat.txt")
        self.touch(ex, "c", "readme.md")
        os.makedirs(os.path.join(ex, "d", "debloat.txt"))
        self.touch(ex, "debloat.txt")
        self.assertEqual(ts.model_count(), 2)

    def test_empty_folder(self):
        os.makedirs(os.path.join(ts.lists_dir(), "examples"))
        self.assertEqual(ts.model_count(), 0)


class InstallClaude(Scratch):
    def install(self, platform, version=b"2.1.0\n", arch=None, rc=0, out="done", checksum="sum"):
        if arch is None:
            os.environ.pop("PROCESSOR_ARCHITECTURE", None)
        else:
            os.environ["PROCESSOR_ARCHITECTURE"] = arch
        self.dl = FakeDownload()
        self.runs = []
        self.prog = object()

        def run(args, timeout=None):
            self.runs.append((args, timeout))
            return rc, out
        manifest = {"platforms": {p: {"checksum": checksum + "-" + p} for p in
                                  ("win32-x64", "win32-arm64", "darwin-arm64", "linux-x64")}}
        with fake_sys(platform), mock.patch.object(fastdl, "download", self.dl), \
                mock.patch.object(ts.urllib.request, "urlopen", return_value=FakeResponse(version)) as u, \
                mock.patch.object(ts, "_json", return_value=manifest) as j, \
                mock.patch.object(ts, "_run", run), \
                mock.patch.object(ts, "claude_path", return_value="/claude"), \
                mock.patch.object(ts.os, "chmod", wraps=os.chmod) as ch:
            self.urlopen, self.json, self.chmod = u, j, ch
            return ts.install_claude(self.prog)

    def test_linux(self):
        self.assertEqual(self.install("linux"), "/claude")
        req = self.urlopen.call_args.args[0]
        self.assertEqual(req.full_url, ts.CLAUDE_BASE + "/latest")
        self.assertEqual(req.header_items(), [("User-agent", "CleanYourTVBetter")])
        self.assertEqual(self.urlopen.call_args.kwargs, {"timeout": 30})
        self.json.assert_called_once_with(ts.CLAUDE_BASE + "/2.1.0/manifest.json")
        exe = os.path.join(self.data, "downloads", "claude-2.1.0.exe")
        self.assertEqual(self.dl.calls, [(ts.CLAUDE_BASE + "/2.1.0/linux-x64/claude", exe,
                                          {"sha256": "sum-linux-x64", "progress": self.prog})])
        self.chmod.assert_called_once_with(exe, 0o755)
        self.assertEqual(self.runs, [([exe, "install", "latest"], 600)])
        self.assertFalse(os.path.exists(exe))

    def test_header_name_exact(self):
        with spy_request() as rq:
            self.install("linux")
        rq.assert_called_once_with(ts.CLAUDE_BASE + "/latest", headers={"User-Agent": "CleanYourTVBetter"})

    def test_linux_arm_env_ignored(self):
        self.install("linux", arch="ARM64")
        self.assertEqual(self.dl.calls[0][2]["sha256"], "sum-linux-x64")

    def test_windows_x64(self):
        self.install("win32", arch="AMD64")
        self.assertEqual(self.dl.calls[0][0], ts.CLAUDE_BASE + "/2.1.0/win32-x64/claude.exe")
        self.assertEqual(self.dl.calls[0][2]["sha256"], "sum-win32-x64")
        self.chmod.assert_not_called()

    def test_windows_no_arch(self):
        self.install("win32")
        self.assertEqual(self.dl.calls[0][2]["sha256"], "sum-win32-x64")

    def test_windows_arm(self):
        self.install("win32", arch="ARM64")
        self.assertEqual(self.dl.calls[0][0], ts.CLAUDE_BASE + "/2.1.0/win32-arm64/claude.exe")
        self.assertEqual(self.dl.calls[0][2]["sha256"], "sum-win32-arm64")

    def test_mac(self):
        self.install("darwin")
        self.assertEqual(self.dl.calls[0][0], ts.CLAUDE_BASE + "/2.1.0/darwin-arm64/claude")

    def test_bad_version(self):
        for v in (b"<html>", b"", b"  \n", b"v2.1.0"):
            with self.assertRaises(RuntimeError) as cm:
                self.install("linux", version=v)
            self.assertEqual(str(cm.exception), "downloads.claude.ai gave an unexpected answer.")
            self.json.assert_not_called()

    def test_version_two_digits_first(self):
        self.install("linux", version=b"12.0.1")
        self.json.assert_called_once_with(ts.CLAUDE_BASE + "/12.0.1/manifest.json")

    def test_setup_failed(self):
        with self.assertRaises(RuntimeError) as cm:
            self.install("linux", rc=2, out="  " + "x" * 5 + "y" * 200 + "\n")
        self.assertEqual(str(cm.exception), "Claude Code setup failed: " + "y" * 200)
        self.assertFalse(os.path.exists(os.path.join(self.data, "downloads", "claude-2.1.0.exe")))

    def test_setup_failed_short(self):
        with self.assertRaises(RuntimeError) as cm:
            self.install("linux", rc=1, out=" nope \n")
        self.assertEqual(str(cm.exception), "Claude Code setup failed: nope")


if __name__ == "__main__":
    unittest.main()
