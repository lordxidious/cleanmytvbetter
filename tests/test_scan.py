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
