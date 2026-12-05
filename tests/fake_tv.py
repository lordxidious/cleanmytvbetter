"""A stand-in TV for the unit tests: answers the adb shell commands the app sends, from a dict of state."""


class FakeTV:
    def __init__(self, installed, disabled=(), refuse=(), reenable=(), answers=None):
        self.installed = list(installed)
        self.disabled = set(disabled)
        self.refuse = set(refuse)          # packages the TV will not turn off
        self.reenable = set(reenable)      # packages the TV turns straight back on
        self.answers = dict(answers or {})  # exact shell command -> (rc, output)
        self.sent = []

    def runner(self, args, timeout=60):
        if args[1:2] == ["-s"]:
            args = [args[0]] + args[3:]
        if args[1] == "get-state":
            return 0, "device\n"
        if args[1] != "shell":
            return 1, "unsupported"
        cmd = args[2]
        self.sent.append(cmd)
        if cmd in self.answers:
            return self.answers[cmd]
        if cmd.startswith("pm list packages"):
            if " -e" in cmd:
                names = [p for p in self.installed if p not in self.disabled]
            elif " -d" in cmd:
                names = [p for p in self.installed if p in self.disabled]
            else:
                names = self.installed
            return 0, "".join("package:%s\n" % p for p in names)
        if cmd.startswith("pm disable-user --user 0 "):
            p = cmd.split()[-1]
            if p not in self.installed:
                return 1, "Exception: Unknown package: %s" % p
            if p in self.refuse:
                return 1, "java.lang.SecurityException: Cannot disable a protected package: %s" % p
            if p not in self.reenable:
                self.disabled.add(p)
            return 0, "Package %s new state: disabled-user" % p
        if cmd.startswith("pm enable "):
            p = cmd.split()[-1]
            self.disabled.discard(p)
            return 0, "Package %s new state: enabled" % p
        return 0, ""
