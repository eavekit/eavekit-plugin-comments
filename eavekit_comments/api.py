import threading
import time
import unicodedata
from typing import Annotated, Any, Literal

from eavekit import Refuse, i18n, public
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi import Path as InPath
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import review, service
from .ids import digest
from .notice import Notice
from .store import Comment
from .words import T

Cid = Annotated[str, InPath(max_length=32, pattern="^[0-9a-z]+$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def fits(cls, value):
        """数据库存不下的字符，在这里就拦住。"""
        if isinstance(value, str) and ("\0" in value or any("\ud800" <= c <= "\udfff" for c in value)):
            raise HTTPException(422, i18n.local(T("bad.text")))
        return value


class NewComment(Strict):
    path: str = Field(max_length=300)
    parent: str | None = Field(None, max_length=32)
    nick: Annotated[str, StringConstraints(strip_whitespace=True, max_length=24)] = ""  # 开了访客登录时用账号的，这里写什么都不算
    mail: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$")] = ""
    link: str = Field("", max_length=300)
    text: Text
    token: str = Field(max_length=80)
    website: str = Field("", max_length=300)  # 藏起来的字段，正常人看不到


class Paths(Strict):
    paths: list[Annotated[str, StringConstraints(max_length=300)]] = Field(max_length=100)


class Key(Strict):
    key: str = Field("", max_length=100)


class State(Strict):
    state: Literal["public", "pending", "spam", "deleted", "restore"]


class Many(State):
    ids: list[Annotated[str, StringConstraints(max_length=32, pattern="^[0-9a-z]+$")]] = Field(min_length=1, max_length=100)


def flat(name: str) -> str:
    """比名字用：全角变半角，不分大小写，不管空格。"""
    return "".join(unicodedata.normalize("NFKC", name).casefold().split())


class Pin(Strict):
    on: bool


class Reply(Strict):
    text: Text


def build(kit) -> APIRouter:
    api, host, notice, limits = APIRouter(), kit.host, Notice(kit), {}
    lock = threading.Lock()

    def get(key: str):
        return host.setting(f"comments_{key}")

    def off() -> bool:
        return host.setting("comments") not in ("review", "trust")  # 写错的一律当关掉

    def hit(who: str, most: str) -> bool:
        """限频。设置改了就换一个新的计数器。"""
        now = get(most), get("window")
        with lock:
            if limits.get(most, (None,))[0] != now:
                limits[most] = now, kit.service("safety").limiter(*now)
            return limits[most][1].hit(who)

    def from_site(request: Request) -> None:
        if request.headers.get("origin") not in [x.strip() for x in get("sites").split(",") if x.strip()]:
            raise HTTPException(403, i18n.local(T("outside")))

    def visitor(request: Request) -> str:
        return kit.service("vault").tag("ip", host.client_ip(request))

    def visitors():
        """开着的访客登录，没装或没开是空。"""
        it = kit.service("visitor")
        return it if it and it.on else None

    def held(it, db: Session, who) -> None:
        """写之前占住他的账号，正在注销的就不写了。"""
        if not it.hold(db, who.id):
            db.rollback()
            raise HTTPException(401, i18n.local(T("sign.in")))

    Db = Annotated[Session, host.db()]
    Me = Annotated[Any, host.user("comments:manage")]
    Tag = Annotated[str, Depends(visitor)]

    def path_of(raw: str) -> str:
        path = service.clean_path(raw)
        if not path:
            raise HTTPException(422, i18n.local(T("bad.path")))
        return path

    # ---------- 网站用 ----------
    @api.get("/v1/comments", dependencies=[public("访客看文章时加载评论，只给已公开的")])
    def read(path: str, db: Db, request: Request, response: Response, before: str | None = None):
        """一篇文章的评论，一页一页给。开了访客登录时，多说哪几条是自己的"""
        path = path_of(path)
        if off():
            return {"open": False, "count": 0, "items": [], "next": None, "token": ""}
        eyes, more = None, {}
        if it := visitors():
            response.headers["Cache-Control"] = "private, no-store"  # 每个人看到的不一样，不能存在中间
            eyes = service.Eyes(it, db, seen(it, db, request))
            more = {"login": True, "waiting": [] if service.older(before) is not None else eyes.waiting(path)}
        elif get("login"):
            more = {"open": False, "login": True, "waiting": [], "away": True}  # 要登录，但现在登录不了。照样能看，只是不能写
        return {**service.read(db, path, before, max(1, min(get("page_size"), 100)), eyes), **more, "token": service.form_token(kit.service("vault"), path, int(time.time()))}

    @api.post("/v1/counts", dependencies=[public("文章列表上显示评论数"), Depends(from_site)])
    def count(body: Paths, db: Db):
        """一批文章各有几条评论"""
        paths = {raw: service.clean_path(raw) for raw in body.paths}
        found = service.counts(db, [p for p in paths.values() if p]) if not off() else {}
        return {raw: found.get(p, 0) for raw, p in paths.items()}

    def seen(it, db: Session, request: Request):
        """看评论的是谁。停用的人照样能看，只当没登录。"""
        try:
            return it.who(db, request)
        except Refuse:
            return None

    def slow(db: Session, tag: str) -> None:
        """限频。撞线的记一次可疑。"""
        safety = kit.service("safety")
        if not hit(tag, "per_visitor"):
            safety.strike(db, tag, T("often"))
            db.commit()  # 抛错会回滚，先把这一次记下来
            raise HTTPException(429, i18n.local(T("often.wait")))
        if not hit("all", "per_site"):
            raise HTTPException(429, i18n.local(T("busy")))

    @api.post("/v1/comments", status_code=201, dependencies=[public("访客写评论，靠限频、封禁和先审后发挡住捣乱的。开了访客登录就要请先登录"), Depends(from_site)])
    def submit(body: NewComment, request: Request, db: Db, tag: Tag):
        """发表评论"""
        safety, vault, path = kit.service("safety"), kit.service("vault"), path_of(body.path)
        if off():
            raise HTTPException(403, i18n.local(T("off")))
        if safety.banned(db, tag):
            raise HTTPException(403, i18n.local(T("banned")))
        it = visitors()
        if not it and get("login"):  # 宁可先不收，也不退回成谁都能写
            raise HTTPException(503, i18n.local(T("away")))
        who = it.must(db, request) if it else None
        nick = who.name if who else body.nick
        if not nick:
            raise HTTPException(422, i18n.local(T("name.need")))
        if flat(nick) in {flat(n) for n in [get("owner"), *get("reserved").split(",")]}:
            raise HTTPException(422, i18n.local(T("name.kept")))
        slow(db, tag)
        parent = None
        if body.parent:
            parent = db.get(Comment, body.parent)
            if not parent or parent.path != path or not service.is_visible(db, parent):
                raise HTTPException(422, i18n.local(T("no.parent")))
        age = service.form_age(vault, path, body.token, int(time.time()))
        if age is not None and age > 86_400:
            raise HTTPException(409, i18n.local(T("old.page")))
        why = service.judge(db, text=body.text, nick=nick, trap=body.website, age=age, min_stay=get("min_stay"), ip_tag=tag)
        hits = review.find(host, body.text, nick, who.link if who else body.link)
        bad = [*why, review.found(hits)] if hits and get("words_to") == "spam" else why
        said = dict(path=path, parent=parent, text=body.text, ip_tag=tag, reasons=bad, trust=host.setting("comments") == "trust", hold=bool(hits))
        if who:
            held(it, db, who)
            row, key = service.create_as(db, vault, who, **said), ""
        else:
            row, key = service.create(db, vault, nick=nick, mail=body.mail, link=body.link, **said)
        if why:
            safety.strike(db, tag, T("spam"))
        host.audit(db, None, "comment.new", row.id, row.state)
        wait = review.begin(db, host, row, hits)
        if not wait:  # 要排队审阅的，有了结论再通知，判成垃圾的就不打扰了
            notice.arrived(db, row)
        notice.settle(db, row)
        db.commit()
        if wait:
            kit.wake(review.TASK)
        # 判成垃圾也只说“待审”，不告诉对方是哪条规则拦的
        return {"id": row.id, "state": "public" if row.state == "public" else "pending", "key": key, "item": item(db, row, it, who)}

    def item(db: Session, row: Comment, it, who) -> dict:
        out = service.public(row, [])
        if it:
            service.Eyes(it, db, who).look([(row, out)])
        return out

    @api.post("/v1/comments/{cid}/edit", dependencies=[public("登录了的访客改自己的评论，改过要重新审"), Depends(from_site)])
    def redo(cid: Cid, body: Reply, request: Request, db: Db, tag: Tag):
        """改自己的评论，重新审过才公开"""
        it = visitors()
        if off() or not it:
            raise HTTPException(403, i18n.local(T("off") if off() else T("off.edit")))
        if kit.service("safety").banned(db, tag):
            raise HTTPException(403, i18n.local(T("banned")))
        who, row = it.must(db, request), db.get(Comment, cid)
        if not row or row.visitor_id != who.id or row.state == "deleted":
            raise HTTPException(404, i18n.local(T("no.comment")))
        if row.text == body.text:
            return {"id": row.id, "state": "public" if row.state == "public" else "pending", "item": item(db, row, it, who)}
        slow(db, tag)
        spam, stay = row.state == "spam", get("min_stay")
        why = service.judge(db, text=body.text, nick=row.nick, trap="", age=stay, min_stay=stay, ip_tag=tag, but=row.id)
        hits = review.find(host, body.text, row.nick, row.link)
        if hits and get("words_to") == "spam":
            why = [*why, review.found(hits)]
        held(it, db, who)
        service.redo(row, body.text, why or (service.reasons(row) if spam else []))  # 判成垃圾的，改一改也不会自己出来
        notice.settle(db, row)
        host.audit(db, None, "comment.edited", row.id, row.state)
        wait = review.begin(db, host, row, hits)
        if not wait:
            notice.arrived(db, row, edited=True)
        db.commit()
        if wait:
            kit.wake(review.TASK)
        return {"id": row.id, "state": "pending", "item": item(db, row, it, who)}

    @api.post("/v1/comments/{cid}/delete", dependencies=[public("访客撤回自己的评论，凭登录状态，或发表时拿到的凭据"), Depends(from_site)])
    def withdraw(cid: Cid, body: Key, request: Request, db: Db):
        """撤回自己的评论"""
        row, it = db.get(Comment, cid), visitors()
        if not row or row.state == "deleted":
            raise HTTPException(404, i18n.local(T("no.comment")))
        who = it.who(db, request) if it and row.visitor_id else None
        if not (who and who.id == row.visitor_id) and not (row.key_hash and row.key_hash == digest(body.key)):
            raise HTTPException(404, i18n.local(T("no.comment")))
        service.move(row, "deleted")
        notice.settle(db, row)
        row.mail = row.mail_tag = ""
        review.by_hand(db, row)
        host.audit(db, None, "comment.withdraw", cid)
        db.commit()
        return {"ok": True}

    def page(text: str, status: int = 200, form: str = "") -> HTMLResponse:
        lang, title, said = i18n.current(), i18n.local(T("stop.title")), i18n.local(text)
        head = f'<!doctype html><html lang="{lang}"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{title}</title>'
        return HTMLResponse(f"{head}<h1>{said}</h1>{form}</html>", status)

    @api.get("/v1/unsubscribe/{cid}/{sign}", dependencies=[public("邮件里的退订链接，打开只显示一个按钮，免得邮箱预先访问就退订了")])
    def ask_stop(cid: Cid, sign: str):
        """退订页，只有一个按钮"""
        return page(T("stop.ask"), form=f'<form method="post"><button>{i18n.local(T("stop.title"))}</button></form>')

    @api.post("/v1/unsubscribe/{cid}/{sign}", dependencies=[public("凭邮件里的签名退订，邮箱自带的退订按钮也用它")])
    def stop(cid: Cid, sign: str, db: Db):
        """退订。没登录写的，留的邮箱也删掉"""
        if not (done := notice.unsubscribe(db, cid, sign)):
            return page(T("stop.bad"), 404)
        db.commit()
        return page(done)

    # ---------- 审核 ----------
    def card(c: Comment) -> dict:
        return {**service.public(c), "path": c.path, "text": c.text, "state": c.state, "mail": service.mail_of(kit.service("vault"), c), "reasons": service.why(c),
                "visitor": c.visitor_id, "edited": c.edited}

    def cards(db: Session, rows: list[Comment]) -> list[dict]:
        """带上楼里已公开的回复，回复别人的带上原话，审核时不用再去翻。"""
        replies: dict[str, list] = {c.id: [] for c in rows if not c.root_id}
        for r in db.scalars(select(Comment).where(Comment.root_id.in_(replies), Comment.state == "public").order_by(Comment.created, Comment.id)):
            replies[r.root_id].append(card(r))
        parents = {p.id: {"nick": service.nick_of(p), "text": p.text} for p in db.scalars(select(Comment).where(Comment.id.in_([c.parent_id for c in rows if c.parent_id])))}
        reviews = review.cards(db, rows)
        out = [{**card(c), "replies": replies.get(c.id, []), "to": parents.get(c.parent_id), "review": reviews.get(c.id)} for c in rows]
        if it := kit.service("visitor"):  # 登录了写的，带上账号的资料：邮箱验证过还是 GitHub，有没有免审、停用
            every = [x for c in out for x in (c, *c["replies"])]
            people = it.cards(db, [x["visitor"] for x in every if x["visitor"]])
            for x in every:
                x["who"] = people.get(x["visitor"])
        return out

    def pick(db: Session, cid: Cid) -> Comment:
        row = db.get(Comment, cid)
        if not row:
            raise HTTPException(404, i18n.local(T("no.comment")))
        return row

    @api.get("/admin/comments")
    def queue(me: Me, db: Db, state: Literal["pending", "public", "spam", "deleted"] = "pending", before: str | None = None, q: str = Query("", max_length=100)):
        """按状态列评论，带各状态的条数。能搜昵称、正文、文章地址和完整的邮箱"""
        query, words = select(Comment).where(Comment.state == state), q.replace("\0", "").strip()
        if words:
            query = query.where(service.matching(kit.service("vault"), words))
        elif state == "public":  # 楼里的回复跟着楼主一起给
            query = query.where(~(service.visible() & Comment.root_id.is_not(None)))
        rows, after = service.paged(db, query, before, max(1, min(get("page_size"), 100)))
        totals = dict(db.execute(select(Comment.state, func.count()).group_by(Comment.state)).all())
        return {"items": cards(db, rows), "next": after, "totals": {s: totals.get(s, 0) for s in ("pending", "public", "spam", "deleted")}}

    @api.post("/admin/comments/{cid}/state")
    def change(cid: Cid, body: State, me: Me, db: Db):
        """改状态：公开、隐藏、垃圾、删除、恢复"""
        row = pick(db, cid)
        switch(db, me, row, body.state)
        db.commit()
        return card(row)

    def switch(db: Session, me, row: Comment, state: str) -> str:
        """改一条的状态，返回原来的。"""
        old = row.state
        if state == "restore":
            state = row.was if old == "deleted" and row.was else old
        service.move(row, state)
        review.by_hand(db, row)
        notice.settle(db, row)
        host.audit(db, me, "comment.state", row.id, f"{old} {state}")
        return old

    @api.post("/admin/comments/state")
    def change_many(body: Many, me: Me, db: Db):
        """一次改很多条，返回每条原来的状态，撤销时用。已经没了的跳过"""
        rows = db.scalars(select(Comment).where(Comment.id.in_(body.ids)).order_by(Comment.id)).all()
        was = {row.id: switch(db, me, row, body.state) for row in rows}
        db.commit()
        return {"was": was}

    @api.post("/admin/comments/{cid}/pin")
    def pin(cid: Cid, body: Pin, me: Me, db: Db):
        """置顶或取消置顶"""
        row = pick(db, cid)
        service.pin(db, row, body.on)
        host.audit(db, me, "comment.pin", cid, "on" if body.on else "off")
        db.commit()
        return card(row)

    @api.post("/admin/comments/{cid}/edit")
    def edit(cid: Cid, body: Reply, me: Me, db: Db):
        """改站长自己写的一条"""
        row = pick(db, cid)
        service.edit(row, body.text)
        notice.changed(db, row)
        host.audit(db, me, "comment.edit", cid)
        db.commit()
        return card(row)

    @api.post("/admin/comments/{cid}/reply", status_code=201)
    def reply(cid: Cid, body: Reply, me: Me, db: Db):
        """以站长身份回复，待审的会一起公开"""
        row = pick(db, cid)
        if row.state != "public":
            service.move(row, "public")
            notice.settle(db, row)
        review.by_hand(db, row)
        made = service.answer(db, row, body.text, get("owner"))
        notice.settle(db, made)
        host.audit(db, me, "comment.reply", made.id, cid)
        db.commit()
        return card(made)

    @api.post("/admin/comments/{cid}/ban")
    def ban(cid: Cid, me: Me, db: Db):
        """封禁这条评论的来源"""
        row = pick(db, cid)
        if not row.ip_tag:
            raise HTTPException(409, i18n.local(T("no.source")))
        done = kit.service("safety").ban(db, row.ip_tag, T("ban.hand"), me)
        db.commit()
        return done

    return api
