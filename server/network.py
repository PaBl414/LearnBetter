"""Private interfaces eligible for the LernBetter LAN listener."""

from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network
import json
import re
import socket
import subprocess
import sys

import psutil


PRIVATE = tuple(IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
PRIVATE_V6 = IPv6Network("fc00::/7")
LOOPBACK = (IPv4Network("127.0.0.0/8"), IPv6Network("::1/128"))
DEFAULT_PORT = 8443


@dataclass(frozen=True)
class Listener:
    name: str
    address: IPv4Address | IPv6Address
    subnet: IPv4Network | IPv6Network
    port: int = DEFAULT_PORT

    def __post_init__(self):
        if not 1 <= self.port <= 65535:
            raise ValueError("Port musi być w zakresie 1–65535.")
        if self.address not in self.subnet or not any(
                self.subnet.version == block.version and self.subnet.subnet_of(block)
                for block in (*PRIVATE, PRIVATE_V6, *LOOPBACK)):
            raise ValueError("Adres nasłuchu musi należeć do prywatnego interfejsu.")

    @property
    def authority(self):
        host = f"[{self.address}]" if self.address.version == 6 else str(self.address)
        return host if self.port == 80 else f"{host}:{self.port}"

    @property
    def url(self):
        return f"http://{self.authority}"


LOCAL = Listener("Tylko ten komputer", IPv4Address("127.0.0.1"), IPv4Network("127.0.0.1/32"))


def private_interfaces():
    stats = psutil.net_if_stats()
    for name, addresses in psutil.net_if_addrs().items():
        if name not in stats or not stats[name].isup:
            continue
        for address in addresses:
            if address.family not in {socket.AF_INET, socket.AF_INET6} or not address.netmask:
                continue
            try:
                ip = ip_address(address.address.split("%", 1)[0])
                if ip.version == 6:
                    mask = f"{int(IPv6Address(address.netmask)):0128b}"
                    prefix = len(mask.rstrip("0"))
                    if "0" in mask[:prefix]:
                        continue
                    subnet = ip_network(f"{ip}/{prefix}", strict=False)
                    if subnet.subnet_of(PRIVATE_V6):
                        yield Listener(name, ip, subnet)
                    continue
                subnet = ip_network(f"{ip}/{address.netmask}", strict=False)
            except ValueError:
                continue
            if any(subnet.subnet_of(block) for block in PRIVATE):
                yield Listener(name, ip, subnet)


def available_listener(listener):
    if listener.address == LOCAL.address and listener.subnet == LOCAL.subnet:
        return True
    return any(item.name == listener.name and item.address == listener.address and item.subnet == listener.subnet
               for item in private_interfaces())


def neighbor_mac(address):
    """Read the local ARP or NDP cache without probing the peer."""
    import ctypes
    import struct

    address = ip_address(address)
    address = getattr(address, "ipv4_mapped", None) or address
    if address.is_loopback:
        return None
    if sys.platform == "linux":
        return linux_neighbor_mac(address)
    if not hasattr(ctypes, "WinDLL"):
        return None
    if address.version == 6:
        return ndp_mac(address)
    target = address.packed
    table = ctypes.WinDLL("iphlpapi").GetIpNetTable
    length = ctypes.c_ulong(0)
    if table(None, ctypes.byref(length), False) != 122 or not 4 <= length.value <= 16 * 1024**2:
        return None
    data = ctypes.create_string_buffer(length.value)
    if table(data, ctypes.byref(length), False):
        return None
    count = struct.unpack_from("<I", data)[0]
    matches = set()
    for index in range(min(count, (length.value - 4) // 24)):
        _, size, mac, ip, kind = struct.unpack_from("<II8s4sI", data, 4 + index * 24)
        if ip == target and size == 6 and kind in (3, 4):
            matches.add(mac[:6].hex(":"))
    return next(iter(matches)) if len(matches) == 1 else None


def linux_neighbor_mac(address):
    family = "-6" if address.version == 6 else "-4"
    target = str(address).split("%", 1)[0]
    try:
        result = subprocess.run(
            ["ip", family, "-j", "neigh", "show", "to", target],
            capture_output=True, check=True, timeout=0.5,
        )
        entries = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    matches = {
        entry["lladdr"].lower() for entry in entries
        if entry.get("dst") == target
        and re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", entry.get("lladdr", ""), re.IGNORECASE)
        and set(entry.get("state", [])) & {"REACHABLE", "STALE", "DELAY", "PROBE", "PERMANENT"}
    }
    return next(iter(matches)) if len(matches) == 1 else None


def ndp_mac(address):
    import ctypes as c

    class Row(c.Structure):
        _fields_ = [("address", c.c_ubyte * 28), ("interface", c.c_uint32), ("luid", c.c_uint64),
                    ("physical", c.c_ubyte * 32), ("length", c.c_uint32), ("state", c.c_uint32),
                    ("flags", c.c_ubyte), ("reachability", c.c_uint32)]

    class Table(c.Structure):
        _fields_ = [("count", c.c_uint32), ("rows", Row * 1)]

    library = c.WinDLL("iphlpapi")
    read = library.GetIpNetTable2
    read.argtypes = [c.c_uint16, c.POINTER(c.c_void_p)]
    read.restype = c.c_uint32
    release = library.FreeMibTable
    release.argtypes = [c.c_void_p]
    release.restype = None
    table = c.c_void_p()
    if read(socket.AF_INET6, c.byref(table)) or not table:
        return None
    try:
        count = c.cast(table, c.POINTER(Table)).contents.count
        if count > 100_000:
            return None
        rows = (Row * count).from_address(table.value + Table.rows.offset)
        scope = getattr(address, "scope_id", None)
        matches = {bytes(row.physical[:6]).hex(":") for row in rows
                   if row.length == 6 and 2 <= row.state <= 6 and not row.flags & 3
                   and bytes(row.address[8:24]) == address.packed
                   and (not scope or str(row.interface) == scope)}
        return next(iter(matches)) if len(matches) == 1 else None
    finally:
        release(table)
