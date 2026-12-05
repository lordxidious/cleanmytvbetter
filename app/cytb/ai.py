"""Runs the chosen AI helper hidden in the background, for TVs with no tested list. Output lines are passed to
a callback so the app can show them; no console window opens."""
import shutil
import subprocess

HELPERS = {
    "claude": {"name": "Claude Code", "exe": "claude"},
    "codex": {"name": "Codex CLI", "exe": "codex"},
    "opencode": {"name": "OpenCode", "exe": "opencode"},
    "local": {"name": "Local Model", "exe": "opencode"},
}


def command(helper, prompt, local_model=""):
    """The argument list for one non-interactive run, from each maker's documented flags."""
    exe = shutil.which(HELPERS[helper]["exe"]) or HELPERS[helper]["exe"]
    if helper == "claude":
        return [exe, "-p", prompt, "--allowedTools", "Bash(adb *),Read", "--output-format", "text"]
    if helper == "codex":
        return [exe, "exec", "--sandbox", "danger-full-access", prompt]
    if helper == "opencode":
        return [exe, "run", prompt]
    if helper == "local":
        if not local_model:
            raise ValueError("choose a local model first")
        return [exe, "run", "--model", "ollama/" + local_model, prompt]
    raise ValueError("unknown helper: %s" % helper)


def installed(helper):
    return shutil.which(HELPERS[helper]["exe"]) is not None


def run(helper, prompt, cwd, on_line, local_model="", env=None):
    """Run the helper in cwd and stream its output lines to on_line. Returns the exit code."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    p = subprocess.Popen(command(helper, prompt, local_model), cwd=cwd, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags, env=env)
    for raw in p.stdout:
        on_line(raw.decode("utf-8", "replace").rstrip())
    return p.wait()


def prompt_for(brand, model, target, keep):
    """The instruction given to the helper: follow CleanYourTV's PROMPT.md for this TV, with the app's rules."""
    return ("Read PROMPT.md in this folder and follow it for my TV, a %s %s at %s, already connected and "
            "authorized over adb (adb -s %s). Use the adb command. Only disable packages with pm disable-user --user 0, never "
            "uninstall. Never disable these: %s. Write the final list of packages you disabled to "
            "cytb-result.txt, one per line." % (brand, model, target, target, ", ".join(sorted(keep))))
