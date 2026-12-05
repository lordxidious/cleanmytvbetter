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
