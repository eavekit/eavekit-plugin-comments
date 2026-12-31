"""旧评论导入。数据是编的，字段照着 Twikoo 1.6.15 存数据库的样子。"""
import argparse
import json

import pytest
from sqlalchemy import select

from eavekit_comments import commands, twikoo
from eavekit_comments.store import Comment

WHEN = 1_700_000_000_000


def old(n, text="<p>你好</p>", **more):
    return {"_id": f"{n:032x}", "uid": "u", "nick": f"访客{n}", "mail": f"v{n}@example.com", "mailMd5": "f" * 32, "link": "", "ua": "Mozilla/5.0 Secret", "ip": "203.0.113.7",
            "master": False, "url": "/posts/a/", "href": "https://www.example.com/posts/a/", "comment": text,
            "created": WHEN + n * 1000, "updated": WHEN + n * 1000, "isSpam": False,
            "$loki": n, "meta": {}, **more}


def reply(n, root, to=None, **more):
    return old(n, rid=f"{root:032x}", pid=f"{to or root:032x}", **more)


def bring(bench, rows, **more):
    with bench.make.begin() as db:
        return twikoo.bring(db, bench.safe, rows, **more)


@pytest.mark.parametrize("html,text", [
    ("<p>你好<br>世界</p><p>第二段</p>", "你好\n世界\n\n第二段"),
    ("<p>看 <strong>这里</strong> 和 <code>x &lt; 1</code></p>", "看 **这里** 和 `x < 1`"),
    ('<p><a href="https://example.com/">https://example.com</a> <a href="https://example.com/b">另一个</a></p>', "https://example.com 另一个 https://example.com/b"),
    ('<p><a href="javascript:alert(1)">点我</a><script>alert(1)</script><img src=x onerror=alert(1)></p>', "点我"),
    ('<p>哈<img class="tk-owo-emotion" src="https://cdn.example/e.png" alt="笑哭">哈</p>', "哈笑哭哈"),
    ("<blockquote><p>原话</p></blockquote><p>同意</p>", "> 原话\n\n同意"),
    ("<pre><code>a = 1\n\nb = `2`\n</code></pre>", "`a = 1`\n\n`b = '2'`"),
    ("<ul><li>一</li><li>二</li></ul>", "· 一\n· 二"),
    ("只有文字 &amp; 符号", "只有文字 & 符号"),
])
def test_words(html, text):
    assert twikoo.words(html) == text


def test_threads_and_states(bench):
    # 故意打乱顺序：回复排在楼主前面
    got = bring(bench, [reply(3, 1, 2), reply(2, 1), old(1), old(4, isSpam=True), old(5, master=True, mail="me@example.com", nick="站长")])
    assert (got.new, got.states["spam"], got.owners, got.problems) == (5, 1, 1, [])
    page = bench.read()
    assert page["count"] == 4 and [i["nick"] for i in page["items"]] == ["站长", "访客1"]
    assert page["items"][0]["owner"] and page["items"][0]["avatar"] == "owner"
    first, second = page["items"][1]["replies"]
    assert (first["nick"], second["nick"], second["parent"]) == ("访客2", "访客3", first["id"])
    assert page["items"][1]["time"] == WHEN + 1000
    assert bench.admin.get("/admin/comments?state=spam").json()["items"][0]["mail"] == "v4@example.com"


def test_twice_is_the_same_as_once(bench):
    bring(bench, [old(1), reply(2, 1)])
    cid = bench.read()["items"][0]["id"]
    bench.set(cid, "deleted")
    got = bring(bench, [old(1), reply(2, 1), reply(3, 1)])  # 又导出一次，多了一条
    assert (got.known, got.new, got.problems) == (2, 1, [])
    assert bench.read()["count"] == 0  # 删掉的不会又冒出来
    bench.set(cid, "restore")
    assert bench.read()["count"] == 3


def test_nothing_is_lost_silently(bench):
    rows = [reply(1, 99), old(2, "<p></p>"), old(3, url="javascript:1"), old(4, created=None), old(5), old(5), reply(6, 5, url="/posts/b/"), old(7, master=True)]
    got = bring(bench, rows, owner_mail="me@example.com")
    assert got.new == 4 and got.new + 4 == got.total and len(got.problems) == 7
    assert not any("@" in line or "203.0.113" in line for line in got.lines())
    assert not any(i["owner"] for i in bench.read()["items"])


def test_moved_posts(bench):
    got = bring(bench, [old(1, url="https://www.example.com/%E6%96%87/?x=1#top"), old(2, url="/old/index.html")], moved={"/old/": "/posts/new/"})
    assert dict(got.paths) == {"/文/": 1, "/posts/new/": 1}


def test_no_ip_or_browser_in_the_database(bench):
    bring(bench, [old(1)])
    with bench.make() as db:
        raw = str(db.execute(select(Comment.__table__)).all())
    assert "访客1" in raw and not any(x in raw for x in ("203.0.113.7", "Mozilla", "v1@example.com", "f" * 32))


def test_formats():
    rows = [old(1), old(2)]
    for raw in (json.dumps(rows), json.dumps({"data": rows}), "\n".join(json.dumps(r) for r in rows)):
        assert len(twikoo.load(raw)) == 2
    for raw in ("{}", "[1]", "不是 JSON"):
        with pytest.raises(ValueError):
            twikoo.load(raw)


def test_command_lists_before_it_writes(bench, tmp_path, capsys):
    file = tmp_path / "old.json"
    file.write_text(json.dumps([old(1)]), "utf-8")
    parser = argparse.ArgumentParser()
    commands.add(parser.add_subparsers(), lambda args: bench.kit)

    def run(*more):
        args = parser.parse_args(["import-twikoo", str(file), *more])
        args.run(args)
        return capsys.readouterr().out

    assert "本次为预览" in run() and bench.read()["count"] == 0
    assert "导入了 1 条" in run("--go") and bench.read()["count"] == 1
