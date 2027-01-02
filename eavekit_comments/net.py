"""往后台填的地址发一次请求。只走 HTTPS，只连公网地址，不跟跳转，收发的长度和总时间都有上限。

出错只抛 Failed，里面是能给人看的原因，不带地址、密钥和对方返回的内容。"""
import http.client
import ipaddress
import json
import socket
import ssl
import threading
from urllib.parse import urlsplit

from .words import T

MOST_SENT, MOST_GOT = 64 * 1024, 256 * 1024
NAT64 = ipaddress.ip_network("64:ff9b::/96")


class Failed(Exception):
    """没问成。why 是原因，能换语言。"""

    def __init__(self, why: str):
        super().__init__(str(why))
        self.why = why


def is_public(address: str) -> bool:
    """是不是公网地址。套着 IPv4 的 IPv6，看里面那个。"""
    ip = ipaddress.ip_address(address.partition("%")[0])
    if ip.version == 6:
        inner = ip.ipv4_mapped or ip.sixtofour or (ipaddress.ip_address(int(ip) & 0xFFFFFFFF) if ip in NAT64 else None)
        if inner:
            return is_public(str(inner))
        if ip.teredo or ip.is_site_local:
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def split(url: str) -> tuple[str, int, str]:
    """拆成主机、端口、路径。不是 https，或者带着账号、空白的不收。"""
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").encode("idna").decode(), parts.port or 443
    except ValueError:  # 端口、域名写错
        raise Failed(T("net.url")) from None
    if parts.scheme != "https" or not host or "@" in parts.netloc or not url.isascii() or not url.isprintable() or " " in url:
        raise Failed(T("net.url"))
    return host, port, (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


def find(host: str, port: int) -> list[str]:
    """查出要连的地址。查到的里面有一个不是公网的就不连；后面直接连查到的这几个，不再查第二次。"""
    try:
        found = [x[4][0] for x in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError):
        raise Failed(T("net.name")) from None
    if not found or not all(is_public(x) for x in found):
        raise Failed(T("net.inside"))
    return list(dict.fromkeys(found))[:3]


def connect(host: str, port: int) -> socket.socket:
    """挨个试，有的机器查得到 IPv6 却连不出去。"""
    addresses = find(host, port)
    for last, address in enumerate(addresses, 1 - len(addresses)):
        try:
            return socket.create_connection((address, port), timeout=5)
        except OSError:
            if not last:
                raise
    raise Failed(T("net.name"))


def wrap(sock: socket.socket, host: str) -> socket.socket:
    return ssl.create_default_context().wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False)


def post(url: str, headers: dict[str, str], body: bytes, seconds: float) -> dict:
    """发 JSON，收 JSON。连上以后一共最多等 seconds 秒，到时间就断开，对方慢慢地吐字也拖不住。"""
    if len(body) > MOST_SENT:
        raise Failed(T("net.long"))
    host, port, path = split(url)
    late = threading.Event()
    conn = http.client.HTTPConnection(host, port, timeout=seconds)
    timer = None
    try:
        conn.sock = wrap(connect(host, port), host)
        conn.sock.settimeout(seconds)
        timer = threading.Timer(seconds, _cut, (conn.sock, late))
        timer.daemon = True
        timer.start()
        if isinstance(conn.sock, ssl.SSLSocket):
            conn.sock.do_handshake()
        conn.request("POST", path, body, {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "eavekit-comments", **headers})
        answer = conn.getresponse()
        if answer.status != 200:
            raise Failed(_refused(answer.status))
        got = answer.read(MOST_GOT + 1)
    except Failed:
        raise
    except ssl.SSLCertVerificationError:
        raise Failed(T("net.cert")) from None
    except (OSError, http.client.HTTPException, ValueError) as e:  # 请求头写错的报错里会带着密钥，不接着往外抛
        raise Failed(T("net.late") if late.is_set() or isinstance(e, TimeoutError) else T("net.down")) from None
    finally:
        if timer:
            timer.cancel()
        conn.close()
    if late.is_set():
        raise Failed(T("net.late"))
    if len(got) > MOST_GOT:
        raise Failed(T("net.odd"))
    try:
        out = json.loads(got)
    except (ValueError, RecursionError):
        raise Failed(T("net.odd")) from None
    if not isinstance(out, dict):
        raise Failed(T("net.odd"))
    return out


def _cut(sock: socket.socket, late: threading.Event) -> None:
    late.set()
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)  # 不走 SSLSocket 自己的，那个会把正在读的状态清掉
    except OSError:
        pass


def _refused(status: int) -> str:
    if status in (401, 403):
        return T("net.key")
    if status == 404:
        return T("net.none")
    if status in (402, 429):
        return T("net.quota")
    return T("net.moved") if 300 <= status < 400 else T("net.status", status=status)
