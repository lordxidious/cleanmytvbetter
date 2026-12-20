import unittest

from app.cytb import scan


class Scan(unittest.TestCase):
    def test_subnet_excludes_self(self):
        hosts = scan.subnet_hosts("192.168.1.20")
        self.assertEqual(len(hosts), 253)
        self.assertNotIn("192.168.1.20", hosts)

    def test_finds_open_hosts_in_order(self):
        open_ = {"192.168.1.50", "192.168.1.7"}
        found = scan.find_tvs("192.168.1.20", probe=lambda h, p: h in open_)
        self.assertEqual(found, ["192.168.1.7", "192.168.1.50"])

    def test_no_network(self):
        real = scan.local_ipv4
        scan.local_ipv4 = lambda: ""
        try:
            self.assertEqual(scan.find_tvs(probe=lambda h, p: True), [])
        finally:
            scan.local_ipv4 = real


if __name__ == "__main__":
    unittest.main()


class AdbVersion(unittest.TestCase):
    def test_platform_tools_version_not_the_protocol(self):
        from app.cytb import tools_setup
        out = "Android Debug Bridge version 1.0.41\nVersion 36.0.0-13206524\nInstalled as C:\\\\adb.exe\n"
        orig = tools_setup._run
        tools_setup._run = lambda args, timeout=0: (0, out)
        try:
            self.assertEqual(tools_setup.adb_version("adb"), "36.0.0")
        finally:
            tools_setup._run = orig


class EveryNetwork(unittest.TestCase):
    def test_all_private_adapters_internet_one_first(self):
        from app.cytb import scan
        fake = lambda host, port, family: [(0, 0, 0, "", (ip, 0)) for ip in ("192.168.56.1", "10.0.0.5", "127.0.0.1", "169.254.3.4")]
        self.assertEqual(scan.local_ipv4s(first="192.168.1.20", resolve=fake), ["192.168.1.20", "192.168.56.1", "10.0.0.5"])

    def test_wireless_debugging_found_over_mdns(self):
        from app.cytb import scan
        out = "List of discovered mdns services\nadb-XYZ\t_adb-tls-connect._tcp\t192.168.1.77:41235\nadb-XYZ\t_adb-tls-pairing._tcp\t192.168.1.77:37001\n"
        run = lambda *a, **k: type("R", (), {"stdout": out})()
        self.assertEqual(scan.mdns_tvs("adb", runner=run), ["192.168.1.77:41235"])

    def test_find_all_scans_each_network_and_adds_mdns(self):
        from app.cytb import scan
        probe = lambda h, p: h in ("192.168.56.101", "10.0.0.9")
        nets, found = scan.find_all("adb", ips=["192.168.56.1", "10.0.0.5"], probe=probe, mdns=lambda exe: ["192.168.1.77:41235"])
        self.assertEqual(found, ["192.168.56.101", "10.0.0.9", "192.168.1.77:41235"])


class AdbFolder(unittest.TestCase):
    def test_adb_runs_in_its_own_folder(self):
        import os
        import tempfile
        from app.cytb import adb
        with tempfile.TemporaryDirectory() as d:
            exe = os.path.join(d, "adb.exe")
            self.assertEqual(adb.home(exe), d)
        self.assertIsNone(adb.home(""))


import ipaddress as _ipaddress
import socket as _socket
import subprocess as _subprocess
from unittest import mock as _mock

from hypothesis import HealthCheck as _HC, given as _given, settings as _settings, strategies as _st


class UdpSock:
    def __init__(self, family, kind, fail=False):
        self.args, self.fail, self.closed, self.connected = (family, kind), fail, False, None

    def connect(self, addr):
        self.connected = addr
        if self.fail:
            raise OSError("no route")

    def getsockname(self):
        return ("192.168.1.20", 50000)

    def close(self):
        self.closed = True


class LocalIp(unittest.TestCase):
    def run_with(self, fail):
        made = []

        def sock(family, kind):
            made.append(UdpSock(family, kind, fail))
            return made[-1]
        with _mock.patch.object(scan.socket, "socket", side_effect=sock):
            ip = scan.local_ipv4()
        return ip, made[0]

    def test_address(self):
        ip, s = self.run_with(False)
        self.assertEqual(ip, "192.168.1.20")
        self.assertEqual(s.args, (_socket.AF_INET, _socket.SOCK_DGRAM))
        self.assertEqual(s.connected, ("192.0.2.1", 9))
        self.assertTrue(s.closed)

    def test_no_network(self):
        ip, s = self.run_with(True)
        self.assertEqual(ip, "")
        self.assertTrue(s.closed)


class Subnet(unittest.TestCase):
    def test_network_not_strict(self):
        real = _ipaddress.ip_network
        with _mock.patch.object(scan.ipaddress, "ip_network", side_effect=real) as net:
            scan.subnet_hosts("10.1.2.7")
        net.assert_called_once_with("10.1.2.7/24", strict=False)

    def test_range(self):
        hosts = scan.subnet_hosts("10.1.2.1")
        self.assertEqual(hosts[0], "10.1.2.2")
        self.assertEqual(hosts[-1], "10.1.2.254")
        self.assertEqual(len(hosts), 253)

    @_settings(derandomize=True, deadline=None, suppress_health_check=[_HC.differing_executors], max_examples=100)
    @_given(_st.integers(0, 2 ** 32 - 1))
    def test_fuzz(self, n):
        ip = str(_ipaddress.IPv4Address(n))
        hosts = scan.subnet_hosts(ip)
        net = _ipaddress.ip_network(ip + "/24", strict=False)
        self.assertEqual(hosts, [str(h) for h in net.hosts() if str(h) != ip])
        self.assertNotIn(ip, hosts)


class Ctx:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class PortOpen(unittest.TestCase):
    def test_defaults(self):
        with _mock.patch.object(scan.socket, "create_connection", return_value=Ctx()) as cc:
            self.assertIs(scan.port_open("1.2.3.4"), True)
        cc.assert_called_once_with(("1.2.3.4", 5555), timeout=0.6)

    def test_given_port(self):
        with _mock.patch.object(scan.socket, "create_connection", return_value=Ctx()) as cc:
            scan.port_open("1.2.3.4", 80, 1)
        cc.assert_called_once_with(("1.2.3.4", 80), timeout=1)

    def test_closed(self):
        with _mock.patch.object(scan.socket, "create_connection", side_effect=OSError("refused")):
            self.assertIs(scan.port_open("1.2.3.4"), False)

    def test_real_loopback_port(self):
        srv = _socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        try:
            self.assertTrue(scan.port_open("127.0.0.1", srv.getsockname()[1], timeout=2))
        finally:
            srv.close()


class FindTvs(unittest.TestCase):
    def test_default_port_and_numeric_order(self):
        seen = set()

        def probe(h, p):
            seen.add(p)
            return h in ("10.0.0.10", "10.0.0.9", "10.0.0.100")
        self.assertEqual(scan.find_tvs("10.0.0.1", probe=probe), ["10.0.0.9", "10.0.0.10", "10.0.0.100"])
        self.assertEqual(seen, {5555})

    def test_given_port(self):
        seen = set()
        scan.find_tvs("10.0.0.1", port=7, probe=lambda h, p: seen.add(p))
        self.assertEqual(seen, {7})

    def test_local_ip_used(self):
        with _mock.patch.object(scan, "local_ipv4", return_value="10.0.0.1"):
            self.assertEqual(scan.find_tvs(probe=lambda h, p: h == "10.0.0.2"), ["10.0.0.2"])

    def test_workers(self):
        real = scan.concurrent.futures.ThreadPoolExecutor
        with _mock.patch.object(scan.concurrent.futures, "ThreadPoolExecutor", side_effect=real) as ex:
            scan.find_tvs("10.0.0.1", probe=lambda h, p: False)
            scan.find_tvs("10.0.0.1", workers=3, probe=lambda h, p: False)
        self.assertEqual([c.args for c in ex.call_args_list], [(64,), (3,)])

    def test_default_probe_is_port_open(self):
        # no real network: every connection attempt is refused by the patch
        with _mock.patch.object(scan.socket, "create_connection", side_effect=OSError("refused")) as cc:
            self.assertEqual(scan.find_tvs("10.0.0.1"), [])
        self.assertEqual(cc.call_count, 253)
        self.assertEqual(cc.call_args.kwargs, {"timeout": 0.6})

    @_settings(derandomize=True, deadline=None, suppress_health_check=[_HC.differing_executors], max_examples=50)
    @_given(_st.sets(_st.integers(1, 254), max_size=20), _st.integers(1, 254))
    def test_fuzz(self, opens, me):
        ip = "172.16.5.%d" % me
        hits = {"172.16.5.%d" % i for i in opens}
        got = scan.find_tvs(ip, probe=lambda h, p: h in hits)
        self.assertEqual(got, ["172.16.5.%d" % i for i in sorted(opens) if i != me])


class LocalIps(unittest.TestCase):
    def resolver(self, ips, seen=None):
        def resolve(host, port, family):
            if seen is not None:
                seen.append((host, port, family))
            return [(0, 0, 0, "", (ip, 0)) for ip in ips]
        return resolve

    def test_resolve_args(self):
        seen = []
        with _mock.patch.object(scan.socket, "gethostname", return_value="pc"):
            scan.local_ipv4s(first="10.0.0.1", resolve=self.resolver([], seen))
        self.assertEqual(seen, [("pc", None, _socket.AF_INET)])

    def test_default_resolver(self):
        with _mock.patch.object(scan.socket, "gethostname", return_value="pc"), \
                _mock.patch.object(scan.socket, "getaddrinfo", side_effect=self.resolver(["10.0.0.7"])) as gai:
            self.assertEqual(scan.local_ipv4s(first="10.0.0.1"), ["10.0.0.1", "10.0.0.7"])
        gai.assert_called_once_with("pc", None, _socket.AF_INET)

    def test_first_from_local_ip(self):
        with _mock.patch.object(scan, "local_ipv4", return_value="10.9.9.9"):
            self.assertEqual(scan.local_ipv4s(resolve=self.resolver([])), ["10.9.9.9"])

    def test_empty_first_kept_out(self):
        self.assertEqual(scan.local_ipv4s(first="", resolve=self.resolver(["10.0.0.2"])), ["10.0.0.2"])

    def test_resolve_error(self):
        def bad(*a):
            raise OSError("no name")
        self.assertEqual(scan.local_ipv4s(first="10.0.0.1", resolve=bad), ["10.0.0.1"])

    def test_resolve_error_after_some(self):
        def gen(*a):
            yield (0, 0, 0, "", ("10.0.0.3", 0))
            raise OSError("x")
        self.assertEqual(scan.local_ipv4s(first="10.0.0.1", resolve=gen), ["10.0.0.1", "10.0.0.3"])

    def test_bad_entry_skipped_and_rest_kept(self):
        self.assertEqual(scan.local_ipv4s(first="nope", resolve=self.resolver(["x", "10.0.0.4", "10.0.0.4", "8.8.8.8"])),
                         ["10.0.0.4"])

    @_settings(derandomize=True, deadline=None, suppress_health_check=[_HC.differing_executors], max_examples=200)
    @_given(_st.lists(_st.one_of(_st.integers(0, 2 ** 32 - 1).map(lambda n: str(_ipaddress.IPv4Address(n))),
                                 _st.sampled_from(["10.0.0.1", "127.0.0.1", "169.254.1.1", "192.168.0.5", "", "a.b"])),
                      min_size=1, max_size=8))
    def test_fuzz(self, ips):
        want = []
        for ip in ips:
            try:
                a = _ipaddress.ip_address(ip)
            except ValueError:
                continue
            if a.is_private and not a.is_loopback and not a.is_link_local and ip not in want:
                want.append(ip)
        self.assertEqual(scan.local_ipv4s(first=ips[0], resolve=self.resolver(ips[1:])), want)


class Result:
    def __init__(self, stdout):
        self.stdout = stdout


class Mdns(unittest.TestCase):
    def test_no_exe(self):
        run = _mock.Mock()
        self.assertEqual(scan.mdns_tvs("", runner=run), [])
        self.assertEqual(scan.mdns_tvs(None, runner=run), [])
        run.assert_not_called()

    def test_runner_args(self):
        run = _mock.Mock(return_value=Result(""))
        scan.mdns_tvs("/x/adb", runner=run)
        run.assert_called_once_with(["/x/adb", "mdns", "services"], cwd=None, capture_output=True, text=True,
                                    timeout=15, creationflags=0)

    def test_runs_in_adb_folder(self):
        import tempfile
        run = _mock.Mock(return_value=Result(""))
        with tempfile.TemporaryDirectory() as d:
            scan.mdns_tvs(d + "/adb", runner=run)
        self.assertEqual(run.call_args.kwargs["cwd"], d)

    def test_no_window_flag(self):
        run = _mock.Mock(return_value=Result(""))
        with _mock.patch.object(_subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            scan.mdns_tvs("adb", runner=run)
        self.assertEqual(run.call_args.kwargs["creationflags"], 0x08000000)

    def test_default_runner_is_subprocess_run(self):
        with _mock.patch.object(_subprocess, "run", return_value=Result("x _adb-tls-connect._tcp 10.0.0.2:5555")) as run:
            self.assertEqual(scan.mdns_tvs("adb"), ["10.0.0.2:5555"])
        run.assert_called_once()

    def test_errors(self):
        for e in (OSError("x"), _subprocess.TimeoutExpired("adb", 15), _subprocess.SubprocessError("y")):
            self.assertEqual(scan.mdns_tvs("adb", runner=_mock.Mock(side_effect=e)), [])

    def test_none_output(self):
        self.assertEqual(scan.mdns_tvs("adb", runner=lambda *a, **k: Result(None)), [])

    def test_none_output_searched_as_empty(self):
        with _mock.patch.object(scan, "MDNS_RE") as rx:
            rx.findall.return_value = []
            scan.mdns_tvs("adb", runner=lambda *a, **k: Result(None))
        rx.findall.assert_called_once_with("")

    def test_parse_sorted_unique(self):
        out = ("svc _adb-tls-connect._tcp. 10.0.0.9:1\nsvc _adb-tls-connect._tcp 10.0.0.10:2\n"
               "svc _adb-tls-connect._tcp 10.0.0.9:1\nsvc _adb-tls-pairing._tcp 10.0.0.3:4\nsvc _adbXtls-connect._tcp 1.1.1.1:1\n")
        self.assertEqual(scan.mdns_tvs("adb", runner=lambda *a, **k: Result(out)), ["10.0.0.10:2", "10.0.0.9:1"])

    @_settings(derandomize=True, deadline=None, suppress_health_check=[_HC.differing_executors], max_examples=200)
    @_given(_st.lists(_st.tuples(_st.sampled_from(["_adb-tls-connect._tcp", "_adb-tls-connect._tcp.", "_adb-tls-pairing._tcp",
                                                   "_adb._tcp", "garbage"]),
                                 _st.sampled_from([" ", "\t", "  ", ""]),
                                 _st.tuples(*[_st.integers(0, 999)] * 4), _st.integers(0, 99999)), max_size=6))
    def test_fuzz(self, rows):
        out = "List of discovered mdns services\n" + "".join(
            "adb-x\t%s%s%s:%d\n" % (svc, sp, ".".join(map(str, ip)), port) for svc, sp, ip, port in rows)
        want = sorted({"%s:%d" % (".".join(map(str, ip)), port) for svc, sp, ip, port in rows
                       if svc.startswith("_adb-tls-connect") and sp})
        self.assertEqual(scan.mdns_tvs("adb", runner=lambda *a, **k: Result(out)), want)


class FindAll(unittest.TestCase):
    def test_default_networks(self):
        with _mock.patch.object(scan, "local_ipv4s", return_value=["10.0.0.1"]):
            nets, found = scan.find_all("adb", probe=lambda h, p: h == "10.0.0.5", mdns=lambda exe: [])
        self.assertEqual((nets, found), (["10.0.0.1"], ["10.0.0.5"]))

    def test_empty_networks_not_replaced(self):
        with _mock.patch.object(scan, "local_ipv4s", return_value=["10.0.0.1"]) as l:
            self.assertEqual(scan.find_all("adb", ips=[], probe=lambda h, p: True, mdns=lambda exe: []), ([], []))
        l.assert_not_called()

    def test_only_four_networks(self):
        ips = ["10.0.%d.1" % i for i in range(6)]
        nets, found = scan.find_all("adb", ips=ips, probe=lambda h, p: h.endswith(".2"), mdns=lambda exe: [])
        self.assertEqual(nets, ips)
        self.assertEqual(found, ["10.0.%d.2" % i for i in range(4)])

    def test_same_tv_on_two_networks_once(self):
        nets, found = scan.find_all("adb", ips=["10.0.0.1", "10.0.0.3"], probe=lambda h, p: h == "10.0.0.2",
                                    mdns=lambda exe: [])
        self.assertEqual(found, ["10.0.0.2"])

    def test_mdns_dedupe(self):
        nets, found = scan.find_all("adb", ips=["10.0.0.1"], probe=lambda h, p: h == "10.0.0.2",
                                    mdns=lambda exe: ["10.0.0.2:41000", "10.0.0.7:1", "10.0.0.7:1", "10.0.0.8:2"])
        self.assertEqual(found, ["10.0.0.2", "10.0.0.7:1", "10.0.0.8:2"])

    def test_mdns_gets_exe_and_default(self):
        seen = []
        scan.find_all("my-adb", ips=[], mdns=lambda exe: seen.append(exe) or [])
        self.assertEqual(seen, ["my-adb"])
        with _mock.patch.object(scan, "mdns_tvs", return_value=["1.2.3.4:5"]) as m:
            self.assertEqual(scan.find_all("my-adb", ips=[]), ([], ["1.2.3.4:5"]))
        m.assert_called_once_with("my-adb")

    def test_default_probe(self):
        # no real network: every connection attempt is refused by the patch
        with _mock.patch.object(scan.socket, "create_connection", side_effect=OSError("refused")) as cc:
            self.assertEqual(scan.find_all("adb", ips=["10.0.0.1"], mdns=lambda exe: []), (["10.0.0.1"], []))
        self.assertEqual(cc.call_count, 253)
