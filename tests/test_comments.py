import threading
import time

import pytest
from conftest import Me
from eavekit import Refuse
from sqlalchemy import select, text

from eavekit_comments import service
from eavekit_comments.store import Comment


def test_review_then_public(bench):
    made = bench.say("第一条 **好**", mail="Me@Example.com", link="javascript:alert(1)").json()
    assert made["state"] == "pending" and made["item"]["link"] == ""
    assert bench.read()["count"] == 0
    seen = bench.admin.get("/admin/comments").json()
    assert seen["totals"]["pending"] == 1 and seen["items"][0]["mail"] == "me@example.com"
    bench.set(made["id"], "public")
    page = bench.read("/posts/a")
    assert page["count"] == 1 and page["items"][0]["html"] == "<p>第一条 <strong>好</strong></p>"
    assert "mail" not in page["items"][0] and "ip_tag" not in str(page)


def test_reply_publishes_and_nests(bench):
    a = bench.say().json()["id"]
    r = bench.admin.post(f"/admin/comments/{a}/reply", json={"text": "谢谢"}).json()
    b = bench.say("再问一句", parent=r["id"]).json()["id"]
    bench.set(b, "public")
    page = bench.read()
    assert page["count"] == 3 and [x["id"] for x in page["items"][0]["replies"]] == [r["id"], b]
    assert page["items"][0]["replies"][0]["owner"] and page["items"][0]["replies"][1]["parent"] == r["id"]
    bench.set(a, "pending")  # 楼主隐藏后，数量和列表要一致
    assert bench.read()["count"] == 0
    assert bench.site.post("/v1/counts", json={"paths": ["/posts/a"]}).json() == {"/posts/a": 0}


def test_queue_shows_the_thread(bench):
    a = bench.say("楼主").json()["id"]
    r = bench.admin.post(f"/admin/comments/{a}/reply", json={"text": "站长回"}).json()["id"]
    b = bench.say("追问", parent=r).json()["id"]
    waiting = bench.admin.get("/admin/comments").json()["items"]
    assert [x["id"] for x in waiting] == [b] and waiting[0]["to"]["text"] == "站长回"
    bench.set(b, "public")
    seen = bench.admin.get("/admin/comments", params={"state": "public"}).json()["items"]
    assert [x["id"] for x in seen] == [a] and [x["id"] for x in seen[0]["replies"]] == [r, b]
    bench.set(a, "pending")  # 楼主藏起来后，公开的回复单独列出来，不会找不到
    assert len(bench.admin.get("/admin/comments", params={"state": "public"}).json()["items"]) == 2


def test_parent_must_match(bench):
    a = bench.say().json()["id"]
    assert bench.say("回复待审的", parent=a).status_code == 422
    bench.set(a, "public")
    assert bench.say("别的文章", path="/posts/b/", parent=a).status_code == 422


def test_paging_with_same_time(bench):
    bench.host.stored["comments_page_size"] = 3
    with bench.make.begin() as db:
        for i in range(8):
            db.add(Comment(path="/posts/a/", nick="n", avatar="", text=str(i), html="", state="public", created=1000))
    seen, before = [], None
    while True:
        page = bench.read(**({"before": before} if before else {}))
        seen += [x["id"] for x in page["items"]]
        before = page["next"]
        if not before:
            break
    assert len(seen) == len(set(seen)) == 8


@pytest.mark.parametrize("more,why", [({"website": "x"}, "填了隐藏字段"), ({"token": "1.bad"}, "表单签名不对"), ({"text": "http://a.b http://c.d http://e.f"}, "3 个链接")])
def test_spam_is_not_revealed(bench, more, why):
    made = bench.say(**more).json()
    assert made["state"] == "pending"
    assert bench.admin.get("/admin/comments", params={"state": "spam"}).json()["items"][0]["reasons"] == [why]


def test_too_fast_and_repeat(bench):
    bench.host.stored["comments_min_stay"] = 3
    bench.say("一样的话")
    bench.say("一样的话")
    spam = bench.admin.get("/admin/comments", params={"state": "spam"}).json()["items"]
    assert spam[0]["reasons"][0].startswith("停留") and spam[0]["reasons"][1:] == ["重复内容"]


def test_token_belongs_to_path(bench):
    token = bench.read("/posts/b/")["token"]
    bench.say(token=token)
    assert bench.admin.get("/admin/comments").json()["totals"]["spam"] == 1


def test_rate_limit_then_ban(bench):
    bench.host.stored["comments_per_visitor"] = 2
    codes = [bench.say(str(i)).status_code for i in range(6)]
    assert codes == [201, 201, 429, 429, 429, 403]
    assert bench.say("别人", ip="5.6.7.8").status_code == 201


def test_ban_only_blocks_writing(bench):
    a = bench.say().json()["id"]
    assert bench.admin.post(f"/admin/comments/{a}/ban").json() == {"id": "b1"}
    assert bench.say("还来").status_code == 403 and bench.read()["open"]


def test_whole_site_limit_follows_the_setting(bench):
    bench.host.stored["comments_per_site"] = 1
    assert [bench.say(str(i), ip=f"1.1.1.{i}").status_code for i in range(3)] == [201, 429, 429]
    bench.host.stored["comments_per_site"] = 9  # 改了马上生效
    assert bench.say("又能发了").status_code == 201


def test_only_from_the_site(bench):
    for origin in ("https://evil.example", ""):
        bench.site.headers["origin"] = origin
        assert bench.say().status_code == 403


def test_off_switch(bench):
    bench.set(bench.say().json()["id"], "public")
    bench.host.stored["comments"] = "off"
    assert bench.read() == {"open": False, "count": 0, "items": [], "next": None, "token": ""}
    assert bench.say(token="x").status_code == 403
    bench.host.stored["comments"] = "review"
    assert bench.read()["count"] == 1


def test_trust_needs_same_person(bench):
    bench.host.stored["comments"] = "trust"
    bench.set(bench.say(mail="a@b.cc").json()["id"], "public")
    assert bench.say("第二条", mail="a@b.cc").json()["state"] == "public"
    assert bench.say("冒用邮箱", mail="a@b.cc", ip="9.9.9.9").json()["state"] == "pending"
    assert bench.say("没留邮箱").json()["state"] == "pending"


def test_visitor_withdraws(bench):
    made = bench.say(mail="a@b.cc").json()
    url = f"/v1/comments/{made['id']}/delete"
    assert bench.site.post(url, json={"key": "nope"}).status_code == 404
    assert bench.site.post(url, json={"key": made["key"]}).status_code == 200
    gone = bench.admin.get("/admin/comments", params={"state": "deleted"}).json()["items"][0]
    assert gone["mail"] == ""


def test_delete_and_restore(bench):
    a = bench.say().json()["id"]
    bench.set(a, "public")
    bench.set(a, "deleted")
    assert bench.read()["count"] == 0
    assert bench.set(a, "restore").json()["state"] == "public"


def test_reserved_name_and_bad_input(bench):
    assert bench.say(nick="站长").status_code == 422
    assert bench.say("   ").status_code == 422
    assert bench.say(mail="不是邮箱").status_code == 422
    assert bench.say(state="public").status_code == 422


def test_sweep(bench):
    day = 86_400_000
    now = int(time.time() * 1000)
    with bench.make.begin() as db:
        old = dict(path="/p/", nick="n", avatar="", text="", html="", mail="x", mail_tag="t", ip_tag="i")
        db.add(Comment(id="dead", state="deleted", updated=now - 8 * day, **old))
        db.add(Comment(id="quiet", state="public", created=now - 400 * day, **old))
        db.add(Comment(id="busy", state="public", created=now - 400 * day, **old))
        db.flush()
        db.add(Comment(id="new", state="public", parent_id="busy", root_id="busy", **old))
    with bench.make.begin() as db:
        service.sweep(db, 7, 30)
    with bench.make() as db:
        assert db.get(Comment, "dead") is None
        assert (db.get(Comment, "quiet").mail, db.get(Comment, "quiet").ip_tag) == ("", "")
        assert (db.get(Comment, "busy").mail, db.get(Comment, "busy").ip_tag) == ("x", "")
        assert db.get(Comment, "new").ip_tag == "i"


def test_emptying_trash_keeps_later_replies(bench):
    root = bench.say("楼主").json()["id"]
    bench.set(root, "public")
    mid = bench.say("中间", parent=root).json()["id"]
    bench.set(mid, "public")
    last = bench.say("后面", parent=mid).json()["id"]
    bench.set(last, "public")
    bench.set(mid, "deleted")
    with bench.make.begin() as db:
        db.get(Comment, mid).updated = 0
        db.flush()
        service.sweep(db, 7, 30)
    assert [r["id"] for r in bench.read()["items"][0]["replies"]] == [last]


def test_flood_gets_one_through(bench):
    bench.host.stored["comments_per_visitor"] = 1
    token = bench.read()["token"]
    codes = []
    threads = [threading.Thread(target=lambda i=i: codes.append(bench.say(str(i), token=token).status_code)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert codes.count(201) == 1 and len(codes) == 8


def test_characters_the_database_cannot_hold(bench):
    assert bench.say("a\x00b").status_code == 422
    assert bench.site.post("/v1/comments", content=b'{"path":"/a/","nick":"\\ud800","text":"x","token":"1.x"}', headers={"content-type": "application/json"}).status_code == 422
    assert bench.say("emoji 😀 和生僻字 𠮷").status_code == 201


def test_cannot_reply_under_hidden_thread(bench):
    root = bench.say("楼主").json()["id"]
    reply = bench.admin.post(f"/admin/comments/{root}/reply", json={"text": "嗯"}).json()["id"]
    bench.set(root, "spam")
    assert bench.say("还能回吗", parent=reply).status_code == 422


def test_nothing_private_in_plain_text(bench):
    bench.say(mail="secret@example.com", ip="203.0.113.77")
    with bench.make() as db:
        raw = str(db.execute(select(Comment.__table__)).all())
    assert "你好" in raw and "secret@example.com" not in raw and "203.0.113.77" not in raw


def test_audit(bench):
    a = bench.say().json()["id"]
    bench.set(a, "public")
    bench.admin.post(f"/admin/comments/{a}/reply", json={"text": "谢谢"})
    assert bench.host.log == [(None, "comment.new", "pending"), (1, "comment.state", "pending public"), (1, "comment.reply", a)]


def test_badge_counts_waiting(bench):
    bench.say()
    bench.set(bench.say("第二条").json()["id"], "public")
    with bench.make() as db:
        assert bench.kit.slot("menu.badge", db, Me(["comments:manage"])) == [("comments", 1)]
        assert bench.kit.slot("menu.badge", db, Me()) == [("comments", 0)]


def test_odd_ids_are_refused(bench):
    for cid in ("%00", "A-B", "x" * 40):
        assert bench.set(cid, "public").status_code == 422
    assert bench.read(before="1000.\0")["items"] == []


@pytest.mark.parametrize("wrong", ["OFF", "off ", "关闭", ""])
def test_miswritten_switch_means_off(bench, wrong):
    bench.host.stored["comments"] = wrong
    assert bench.read()["open"] is False and bench.say(token="x").status_code == 403


def test_odd_page_size_still_reads(bench):
    bench.set(bench.say().json()["id"], "public")
    for size in (-5, 0, 10**6):
        bench.host.stored["comments_page_size"] = size
        assert len(bench.read()["items"]) == 1


@pytest.mark.parametrize("key", ["min_stay", "per_visitor", "per_site", "window", "trash_days", "tag_days"])
def test_numbers_out_of_range_still_work(bench, key):
    """设置页存不下；早就存着的当没填，发评论和清理照常。"""
    for number in (-1, 10**9):
        with pytest.raises(Refuse):
            bench.kit.clean_setting(f"comments_{key}", number)
        bench.host.stored[f"comments_{key}"] = number
        assert bench.say(f"第 {number} 条").status_code < 300
        with bench.host.session() as db:
            bench.kit.plugins[-1].sweep(db)


def test_search(bench):
    a = bench.say("今天 100% 下雨", mail="rain@example.com").json()["id"]
    b = bench.say("晴天", nick="小晴", path="/posts/weather/").json()["id"]
    r = bench.admin.post(f"/admin/comments/{a}/reply", json={"text": "带伞"}).json()["id"]

    def find(q, state="pending"):
        got = bench.admin.get("/admin/comments", params={"q": q, "state": state}).json()
        return [x["id"] for x in got["items"]]

    assert find("小晴") == find("weather") == [b] and find("没有的") == []
    assert find("100%", "public") == find("Rain@Example.com", "public") == [a] and find("1_0", "public") == []  # 百分号和下划线就是它自己
    assert find("带伞", "public") == [r]  # 楼里的回复也搜得到
    assert find("example.com", "public") == [] and find("\0") == [b]


def test_many_at_once(bench):
    ids = [bench.say(f"第 {i} 条").json()["id"] for i in range(3)]
    bench.set(ids[2], "spam")
    got = bench.admin.post("/admin/comments/state", json={"ids": [*ids, "gone"], "state": "public"}).json()
    assert got == {"was": {ids[0]: "pending", ids[1]: "pending", ids[2]: "spam"}} and bench.read()["count"] == 3
    assert sum(a == "comment.state" for _, a, _ in bench.host.log) == 4  # 每条都有记录
    for bad in ({"ids": [], "state": "public"}, {"ids": ids, "state": "x"}, {"ids": ["A-B"], "state": "public"}, {"ids": ["a"] * 101, "state": "public"}):
        assert bench.admin.post("/admin/comments/state", json=bad).status_code == 422


def test_pinned_comes_first_and_once(bench):
    bench.host.stored["comments_page_size"] = 2
    ids = [bench.say(f"第 {i} 条").json()["id"] for i in range(5)]
    pin = lambda cid, on=True: bench.admin.post(f"/admin/comments/{cid}/pin", json={"on": on}).status_code
    assert pin(ids[0]) == 409  # 没公开的不行
    bench.admin.post("/admin/comments/state", json={"ids": ids, "state": "public"})
    assert pin(ids[0]) == 200
    first = bench.read()
    second = bench.read(before=first["next"])
    assert [x["id"] for x in first["items"]] == [ids[0], ids[4], ids[3]] and first["items"][0]["pinned"] and first["count"] == 5
    assert [x["id"] for x in second["items"]] == [ids[2], ids[1]] and second["next"] is None
    assert [pin(i) for i in ids[1:4]] == [200, 200, 409]
    assert pin(ids[0], False) == 200 and pin(ids[3]) == 200
    reply = bench.admin.post(f"/admin/comments/{ids[0]}/reply", json={"text": "嗯"}).json()["id"]
    assert pin(reply) == 409


def test_edit_only_my_own(bench):
    a = bench.say("访客说的").json()["id"]
    r = bench.admin.post(f"/admin/comments/{a}/reply", json={"text": "打错子了"}).json()["id"]
    assert bench.admin.post(f"/admin/comments/{r}/edit", json={"text": "打错**字**了"}).json()["html"] == "<p>打错<strong>字</strong>了</p>"
    assert bench.admin.post(f"/admin/comments/{a}/edit", json={"text": "替他改"}).status_code == 409
    assert "替他改" not in str(bench.read())


@pytest.mark.parametrize("can,status", [(None, 401), ("", 403)])
def test_new_actions_need_the_permission(bench, can, status):
    head = {} if can is None else {"x-can": can}
    for path, body in (("state", {"ids": ["a"], "state": "public"}), ("a/pin", {"on": True}), ("a/edit", {"text": "x"})):
        assert bench.site.post(f"/admin/comments/{path}", json=body, headers=head).status_code == status


def test_old_table_goes_on(bench):
    """0.1.0 的表没有置顶这一列，升上来旧评论都在，也都没置顶。"""
    bench.set(bench.say("旧的").json()["id"], "public")
    with bench.make.begin() as db:
        db.execute(text("ALTER TABLE comments DROP COLUMN pinned"))
    bench.kit.prepare()
    (old,) = bench.read()["items"]
    assert old["html"] == "<p>旧的</p>" and old["pinned"] is False
