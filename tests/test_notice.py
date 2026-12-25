"""谁会收到通知。邮件是假的，只记下排了什么。"""
import re

import pytest
from conftest import Bench
from eavekit import Plugin


class Post(Plugin):
    name, protocol, provides = "post", "0.1", ("mail",)

    def setup(self, kit):
        self.box = {}
        kit.provide("mail", self)

    def later(self, db, key, to, subject, text, *, minutes=0, stop=""):
        self.box[key] = {"to": to, "subject": subject, "text": text, "minutes": minutes, "stop": stop}

    def cancel(self, db, key):
        return self.box.pop(key, None) is not None


@pytest.fixture
def post():
    return Post()


@pytest.fixture
def bench(site, post):
    return Bench(site, [post])


def replied(bench, mail="b@example.com"):
    a = bench.say("我先说", mail="a@example.com").json()["id"]
    bench.set(a, "public")
    b = bench.say("我来回", parent=a, nick="小乙", mail=mail).json()["id"]
    bench.set(b, "public")
    return a, b


def test_owner_is_told(bench):
    bench.say()
    bench.say("垃圾", website="x")
    ((title, body, link),) = bench.host.told
    assert title == "网站有新评论" and "https://www.example.com/posts/a/" in body and link.endswith("/#comments")


def test_visitor_hears_about_a_reply(bench, post):
    _, b = replied(bench)
    letter = post.box[f"reply {b}"]
    assert letter["to"] == "a@example.com" and "小乙" in letter["subject"] and "我来回" in letter["text"] and "b@example.com" not in str(letter)
    bench.set(b, "pending")  # 没来得及发就撤了
    assert not post.box
    bench.set(b, "public")
    assert len(post.box) == 1


def test_letter_follows_the_edit(bench, post):
    a = bench.say("我先说", mail="a@example.com").json()["id"]
    r = bench.admin.post(f"/admin/comments/{a}/reply", json={"text": "打错子了"}).json()["id"]
    edit = lambda text: bench.admin.post(f"/admin/comments/{r}/edit", json={"text": text}).status_code
    assert edit("打错字了") == 200 and "打错字了" in post.box[f"reply {r}"]["text"]
    post.box.clear()  # 已经寄出去的，改了不再寄
    assert edit("又改一次") == 200 and not post.box


def test_nobody_writes_to_themselves(bench, post):
    replied(bench, mail="a@example.com")
    assert not post.box


def test_unsubscribe(bench, post):
    a, b = replied(bench)
    link = post.box[f"reply {b}"]["stop"].removeprefix("https://admin.example.com")
    assert "<button>" in bench.site.get(link).text and "a@example.com" in bench.admin.get("/admin/comments?state=public").text
    assert bench.site.post(re.sub(".$", "?", link)).status_code == 404
    assert bench.site.post(link).status_code == 200
    assert "a@example.com" not in bench.admin.get("/admin/comments?state=public").text


def test_no_letters_without_an_unsubscribe_address(bench, post):
    bench.host.stored["comments_api"] = ""
    replied(bench)
    assert not post.box


def test_undo_works_after_the_address_is_gone(bench, post):
    """排着的通知，接口地址清空以后照样撤得掉。"""
    _, b = replied(bench)
    bench.host.stored["comments_api"] = ""
    bench.set(b, "deleted")
    assert not post.box
