"""连外面的那一层：哪些地址不连，收发多少、等多久。对方是本机的假服务，不连真的。"""
import socket
import threading
import time

import pytest

from eavekit_comments import net


@pytest.mark.parametrize("address,ok", [
    ("93.184.215.14", True), ("2606:4700::1111", True), ("127.0.0.1", False), ("10.1.2.3", False), ("172.16.0.1", False), ("192.168.1.1", False),
    ("169.254.169.254", False), ("100.64.0.1", False), ("0.0.0.0", False), ("224.0.0.1", False), ("240.0.0.1", False), ("::1", False), ("::", False),
    ("fe80::1%eth0", False), ("fd00::1", False), ("fec0::1", False), ("ff02::1", False), ("::ffff:127.0.0.1", False), ("::ffff:93.184.215.14", True),
    ("64:ff9b::7f00:1", False), ("64:ff9b::a00:1", False), ("2002:7f00:1::", False), ("2001:0:4136:e378:8000:63bf:3fff:fdd2", False),
])
def test_only_public_addresses(address, ok):
    assert net.is_public(address) is ok


@pytest.mark.parametrize("url", ["", "http://a.example", "ftp://a.example", "https://", "https://u:p@a.example", "https://a.example:x/", "https://a.example/ x",
                                 "https://a.example/\r\nx: y", "//a.example", "https://a.example/中文"])
def test_bad_urls(url):
    with pytest.raises(net.Failed):
        net.split(url)


def test_url_parts():
    assert net.split("https://a.example/v1/x?y=1") == ("a.example", 443, "/v1/x?y=1") and net.split("https://a.example:8443") == ("a.example", 8443, "/")


def names(monkeypatch, *addresses):
    monkeypatch.setattr(net.socket, "getaddrinfo", lambda *_, **__: [(2, 1, 6, "", (a, 443)) for a in addresses])


def test_one_inside_address_is_enough_to_stop(monkeypatch):
    monkeypatch.setattr(net.socket, "create_connection", lambda *_, **__: pytest.fail("不该连"))
    for some in (["127.0.0.1"], ["93.184.215.14", "10.0.0.1"]):
        names(monkeypatch, *some)
        with pytest.raises(net.Failed, match="内网"):
            net.post("https://a.example/", {}, b"{}", 1)


def test_connects_to_the_address_it_checked(monkeypatch):
    names(monkeypatch, "93.184.215.14")
    seen = []

    def connect(where, timeout):
        seen.append(where)
        raise ConnectionRefusedError

    monkeypatch.setattr(net.socket, "create_connection", connect)
    with pytest.raises(net.Failed, match="无法连接"):
        net.post("https://a.example/", {}, b"{}", 1)
    assert seen == [("93.184.215.14", 443)]


@pytest.fixture
def server(monkeypatch):
    """回什么由测试定：一串字节，中间的数字是停几秒。"""
    door = socket.create_server(("127.0.0.1", 0))
    say, got = [], []

    def work():
        while True:
            try:
                conn, _ = door.accept()
            except OSError:
                return
            with conn:
                head = b""
                while not head.endswith(b"}"):  # 正文也要收完，不然关连接时对方会丢掉没读的
                    head += conn.recv(65536)
                got.append(head)
                try:
                    for x in say:
                        time.sleep(x) if isinstance(x, float) else conn.sendall(x)
                except OSError:
                    pass

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    monkeypatch.setattr(net, "find", lambda *_: ["127.0.0.1"])
    monkeypatch.setattr(net, "wrap", lambda sock, _: sock)
    yield f"https://a.example:{door.getsockname()[1]}/x", say, got
    door.close()


def reply(body, status="200 OK"):
    return f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body


def test_post(server):
    url, say, got = server
    say[:] = [reply(b'{"a": 1}')]
    assert net.post(url, {"X-Key": "k"}, b'{"b":2}', 2) == {"a": 1}
    assert got[0].startswith(b"POST /x HTTP/1.1") and b"X-Key: k" in got[0] and b"Host: a.example" in got[0]


@pytest.mark.parametrize("answer,why", [
    (reply(b"", "302 Found\r\nLocation: https://127.0.0.1/"), "跳转"), (reply(b"", "401 No"), "密钥"), (reply(b"", "404 No"), "不存在"), (reply(b"", "429 No"), "额度"),
    (reply(b"secret", "500 No"), "500"), (reply(b"[]"), "格式"), (reply(b"<html>"), "格式"), (reply(b"[" * 200_000), "格式"),
    (reply(b" " * (net.MOST_GOT + 1)), "过长"), (b"what", "无法连接"),
])
def test_bad_answers(server, answer, why):
    url, say, got = server
    say[:] = [answer]
    with pytest.raises(net.Failed, match=why) as e:
        net.post(url, {}, b"{}", 2)
    assert len(got) == 1 and "secret" not in str(e.value)


@pytest.mark.parametrize("slow", [[3.0], [b"HTTP/1.1 200 OK\r\n", *[b"a: b\r\n", 0.2] * 15], [b"HTTP/1.1 200 OK\r\nContent-Length: 99\r\n\r\n", *[b" ", 0.2] * 15]])
def test_total_time_is_limited(server, slow):
    """一点一点地吐，每次都不算超时，也要到点就断。"""
    url, say, _ = server
    say[:] = slow
    begin = time.monotonic()
    with pytest.raises(net.Failed, match="超时"):
        net.post(url, {}, b"{}", 0.6)
    assert time.monotonic() - begin < 1.5


def test_bad_header_does_not_leak(server):
    url, *_ = server
    with pytest.raises(net.Failed) as e:
        net.post(url, {"X-Key": "top\nsecret"}, b"{}", 1)
    assert "secret" not in str(e.value) and e.value.__suppress_context__


def test_sends_only_so_much():
    with pytest.raises(net.Failed, match="过长"):
        net.post("https://a.example/", {}, b"x" * (net.MOST_SENT + 1), 1)
