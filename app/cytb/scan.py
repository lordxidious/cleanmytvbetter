"""Finds TVs on the local network with ADB open on port 5555."""
import concurrent.futures
import ipaddress
import socket


def local_ipv4():
    """This PC's address on the network that reaches the internet, or "" when there is none."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))     # TEST-NET address: no packet is sent for a UDP connect
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def subnet_hosts(ip):
    """Every host address in the /24 around ip, except ip itself."""
    net = ipaddress.ip_network(ip + "/24", strict=False)
    return [str(h) for h in net.hosts() if str(h) != ip]


def port_open(host, port=5555, timeout=0.6):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def find_tvs(ip=None, port=5555, workers=64, probe=port_open):
    """Sorted addresses in this PC's /24 that answer on port. Returns [] when there is no network."""
    ip = ip or local_ipv4()
    if not ip:
        return []
    hosts = subnet_hosts(ip)
    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        hits = [h for h, ok in zip(hosts, ex.map(lambda h: probe(h, port), hosts)) if ok]
    return sorted(hits, key=lambda a: tuple(int(x) for x in a.split(".")))


def local_ipv4s(first=None, resolve=None):
    """Every private IPv4 address of this PC, the one that reaches the internet first. A PC with VirtualBox,
    a VPN or a second network card has several, and the TV may be on any of them."""
    found = [first if first is not None else local_ipv4()]
    try:
        for info in (resolve or socket.getaddrinfo)(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    out = []
    for ip in found:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.is_private and not a.is_loopback and not a.is_link_local and ip not in out:
            out.append(ip)
    return out


MDNS_RE = __import__("re").compile(r"_adb-tls-connect\._tcp\.?\s+(\d{1,3}(?:\.\d{1,3}){3}:\d{1,5})")


def mdns_tvs(adb_exe, runner=None):
    """TVs with Wireless debugging on, as ip:port, from adb's own mDNS discovery (adb mdns services)."""
    import subprocess
    if not adb_exe:
        return []
    try:
        from .adb import home
        out = (runner or subprocess.run)([adb_exe, "mdns", "services"], cwd=home(adb_exe), capture_output=True, text=True, timeout=15,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return sorted(set(MDNS_RE.findall(out or "")))


def find_all(adb_exe, ips=None, probe=port_open, mdns=None):
    """Every TV this PC can see: port 5555 on each of its networks, then Wireless debugging over mDNS.
    Returns (networks scanned, found)."""
    ips = local_ipv4s() if ips is None else ips
    found = []
    for ip in ips[:4]:
        found += [h for h in find_tvs(ip, probe=probe) if h not in found]
    for t in (mdns or mdns_tvs)(adb_exe):
        if t.split(":")[0] not in found and t not in found:
            found.append(t)
    return ips, found
