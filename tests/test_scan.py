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
