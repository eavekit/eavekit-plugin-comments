"""开了访客登录以后。没装、没开时和以前一样，别的测试管着。"""
import pytest
from conftest import Bench
from eavekit.sql import is_mysql
from sqlalchemy import inspect, select, text
from test_notice import Post
from visitors import Visitors

from eavekit_comments.store import Comment

P = "/posts/a/"


@pytest.fixture
def bench(site):
    it = Bench(site, [Post(), Visitors()])
    it.post, it.people = it.kit.service("mail"), it.kit.service("visitor")
    it.people.add("a", "小乙", "a@example.com")
    it.people.add("b", "小丙", "b@example.com")
    yield it
    it.kit.stop()


def plug(bench):
    return next(p for p in bench.kit.plugins if p.name == "comments")


def say(bench, who, words="你好", **more):
    token = bench.read()["token"]
    return bench.site.post("/v1/comments", headers={"x-who": who}, json={"path": P, "text": words, "token": token, **more})


def read(bench, who=""):
    return bench.site.get("/v1/comments", params={"path": P}, headers={"x-who": who}).json()


def test_only_after_login(bench):
    assert say(bench, "").status_code == 401 and bench.say().status_code == 401
    bench.people.all["a"].blocked = True
    assert say(bench, "a").status_code == 403 and read(bench, "a")["login"]
    bench.people.on = False  # 关了就和以前一样
    assert bench.say().status_code == 201 and "login" not in read(bench) and "mine" not in str(read(bench))


def test_name_comes_from_the_account(bench):
    got = say(bench, "a", nick="站长", mail="fake@example.com", link="https://evil.example.com").json()
    assert got["item"]["nick"] == "小乙" and got["item"]["link"] == "https://example.com/me" and got["item"]["mine"] and got["key"] == ""
    (card,) = bench.admin.get("/admin/comments").json()["items"]
    assert card["who"] == {"id": "a", "way": "mail", "trusted": False} and card["mail"] == ""
    bench.people.add("c", "站长")  # 名字正好是站长的，写不了
    assert say(bench, "c").status_code == 422


def test_i_see_mine(bench):
    mine, other = say(bench, "a", "我的").json()["id"], say(bench, "b", "他的话").json()["id"]
    page = read(bench, "a")
    assert [c["id"] for c in page["waiting"]] == [mine] and page["waiting"][0]["text"] == "我的" and page["items"] == []
    assert read(bench)["waiting"] == [] and read(bench, "b")["waiting"][0]["id"] == other
    bench.set(mine, "public")
    bench.set(other, "public")
    items = {c["id"]: c for c in read(bench, "a")["items"]}
    assert items[mine]["mine"] and items[mine]["face"] == "/v1/visitor/face/a" and not items[other]["mine"] and "text" not in items[other]
    got = bench.site.get("/v1/comments", params={"path": P})
    assert "no-store" in got.headers["cache-control"] and "example.com\"" not in got.text


def test_spam_looks_like_waiting(bench):
    say(bench, "a", "垃圾", website="x")
    (c,) = read(bench, "a")["waiting"]
    assert "spam" not in str(read(bench, "a")) and c["text"] == "垃圾"
    cid = c["id"]
    assert bench.site.post(f"/v1/comments/{cid}/edit", headers={"x-who": "a"}, json={"text": "改得很干净"}).json()["state"] == "pending"
    assert bench.admin.get("/admin/comments", params={"state": "spam"}).json()["items"][0]["id"] == cid  # 改一改也不会自己出来


def test_change_goes_back_to_review(bench):
    bench.people.all["a"].trusted = True
    made = say(bench, "a", "第一版").json()
    assert made["state"] == "public"  # 站长点过免审
    url = f"/v1/comments/{made['id']}/edit"
    assert bench.site.post(url, headers={"x-who": "b"}, json={"text": "替他改"}).status_code == 404
    assert bench.site.post(url, json={"text": "未登录"}).status_code == 401
    assert bench.site.post(url, headers={"x-who": "a", "origin": "https://evil.example.net"}, json={"text": "别的网站"}).status_code == 403
    assert bench.site.post(url, headers={"x-who": "a"}, json={"text": "第一版"}).json()["state"] == "public"  # 没改
    got = bench.site.post(url, headers={"x-who": "a"}, json={"text": "第 **二** 版"}).json()
    assert got["state"] == "pending" and got["item"]["edited"] and "<strong>" in got["item"]["html"] and read(bench)["items"] == []
    assert bench.host.told[-1][0] == "有人改了评论"
    r = bench.admin.post(f"/admin/comments/{made['id']}/reply", json={"text": "好"}).json()["id"]
    assert bench.site.post(f"/v1/comments/{r}/edit", headers={"x-who": "a"}, json={"text": "改站长的"}).status_code == 404


def test_known_people_when_relaxed(bench):
    bench.host.stored["comments"] = "trust"
    first = say(bench, "a", "第一条").json()
    bench.set(first["id"], "public")
    assert first["state"] == "pending" and say(bench, "a", "第二条").json()["state"] == "public" and say(bench, "b", "我是新来的").json()["state"] == "pending"


def test_take_back(bench):
    cid = say(bench, "a").json()["id"]
    url = f"/v1/comments/{cid}/delete"
    assert [bench.site.post(url, headers={"x-who": w}, json={}).status_code for w in ("", "b", "a", "a")] == [404, 404, 200, 404]


def test_old_ones_stay_old(bench):
    """登录前留的，邮箱一样也不归他。"""
    bench.people.on = False
    old = bench.say("以前的", mail="a@example.com").json()
    bench.set(old["id"], "public")
    bench.people.on = True
    (c,) = read(bench, "a")["items"]
    assert c["old"] and not c["mine"]
    assert bench.site.post(f"/v1/comments/{old['id']}/edit", headers={"x-who": "a"}, json={"text": "认领"}).status_code == 404
    assert bench.site.post(f"/v1/comments/{old['id']}/delete", json={"key": old["key"]}).json() == {"ok": True}  # 凭以前的凭据还能撤


def test_letters(bench):
    a = say(bench, "a", "我先说").json()["id"]
    bench.set(a, "public")
    me = say(bench, "a", "自己接着说", parent=a).json()["id"]
    bench.set(me, "public")
    assert not bench.post.box
    b = say(bench, "b", "我来回", parent=a).json()["id"]
    bench.set(b, "public")
    letter = bench.post.box[f"reply {b}"]
    assert letter["to"] == "a@example.com" and "b@example.com" not in str(letter)
    stop = letter["stop"].removeprefix("https://admin.example.com")
    assert "已退订" in bench.site.post(stop).text and bench.people.muted == ["a"]
    b = say(bench, "b", "再回", parent=a).json()["id"]
    bench.set(b, "public")
    assert f"reply {b}" not in bench.post.box


def gone(bench, how):
    with bench.make() as db:
        bench.kit.emit("visitor.purged", db, "a", how)
        db.commit()
        return db.scalars(select(Comment).order_by(Comment.created)).all()


def talk(bench):
    """甲说，乙回，甲再回；甲另说一条，自己接一句；乙说一条。"""
    made = {}
    for key, who, parent in (("a1", "a", None), ("b1", "b", "a1"), ("a2", "a", "b1"), ("a3", "a", None), ("a4", "a", "a3"), ("b2", "b", None)):
        made[key] = say(bench, who, f"原话 {key}", **({"parent": made[parent]} if parent else {})).json()["id"]
        bench.set(made[key], "public")
    return made


def test_leave_the_words(bench):
    made = talk(bench)
    assert bench.post.box
    rows = {c.id: c for c in gone(bench, "keep")}
    assert len(rows) == 6 and not bench.post.box
    c = rows[made["a1"]]
    assert (c.nick, c.link, c.avatar, c.ip_tag, c.visitor_id, c.text) == ("已注销", "", "", "", "", "原话 a1") and rows[made["b1"]].nick == "小丙"
    assert not any(c["old"] for c in read(bench)["items"] if c["nick"] == "已注销")


def test_take_the_words_too(bench):
    made = talk(bench)
    rows = {c.id: c for c in gone(bench, "delete")}
    assert set(rows) == {made["a1"], made["b1"], made["b2"]}  # 别人回复过的留个空位
    assert rows[made["a1"]].text == "" and "原话" not in rows[made["a1"]].html and rows[made["b1"]].text == "原话 b1"
    page = read(bench)
    assert page["count"] == 3 and "小乙" not in str(page) and not bench.post.box


def test_goodbye_is_heard_while_comments_are_off(site):
    """评论插件关着时有人注销，也要处理。"""
    it = Bench(site, [Post(), Visitors()])
    it.kit.service("visitor").add("a", "小乙")
    say(it, "a")
    it.kit.live = lambda: [p for p in it.kit.plugins if p.name != "comments"]
    assert not gone(it, "delete")
    it.kit.stop()


def test_old_table_gets_the_new_columns(site):
    it = Bench(site)
    cid = it.say("升级前的").json()["id"]
    with site.session() as db:
        key = site.eng.dialect.identifier_preparer.quote_identifier("key")
        done = f"DELETE FROM plugin_migrations WHERE {key} = 'comments:visitor_index'"
        drop = "DROP INDEX ix_comments_visitor" + (" ON comments" if is_mysql(db) else "")
        for sql in (done, drop, "ALTER TABLE comments DROP COLUMN visitor_id", "ALTER TABLE comments DROP COLUMN edited"):
            db.execute(text(sql))
        db.commit()
    it.kit.prepare()
    it.set(cid, "public")
    assert it.read()["count"] == 1 and "ix_comments_visitor" in {i["name"] for i in inspect(site.eng).get_indexes("comments")}


def test_must_login_never_falls_back(bench, site):
    site.stored["comments_login"] = True
    mine = say(bench, "a").json()["id"]
    assert not plug(bench).troubles(None)
    bench.people.on = False
    assert bench.say().status_code == 503 and say(bench, "a").status_code == 503
    assert bench.site.post(f"/v1/comments/{mine}/edit", headers={"x-who": "a"}, json={"text": "改"}).status_code == 403
    assert read(bench)["login"] and read(bench)["away"] and not read(bench)["open"] and plug(bench).troubles(None)
    site.stored["comments"] = "off"
    assert not plug(bench).troubles(None)


def test_must_login_without_the_plugin(site):
    it = Bench(site)
    site.stored["comments_login"] = True
    assert it.say().status_code == 503
    it.kit.stop()


def test_no_words_slip_through_while_leaving(bench):
    mine = say(bench, "a", "原来的").json()["id"]
    bench.people.left["a"] = "delete"  # 还认得出是他，但占不住了：正在注销
    assert say(bench, "a").status_code == 401
    assert bench.site.post(f"/v1/comments/{mine}/edit", headers={"x-who": "a"}, json={"text": "改"}).status_code == 401
    with bench.make() as db:
        assert db.scalars(select(Comment.text)).all() == ["原来的"]


@pytest.mark.parametrize("how", ["keep", "delete"])
def test_missed_goodbyes_are_caught_up(bench, how):
    say(bench, "a", "甲的")
    say(bench, "b", "乙的")
    bench.people.left["a"] = how
    with bench.make() as db:
        plug(bench).catch_up(db)
        rows = {c.text: c.nick for c in db.scalars(select(Comment))}
    assert rows == ({"甲的": "已注销", "乙的": "小丙"} if how == "keep" else {"乙的": "小丙"})
