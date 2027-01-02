import hmac
import json
import re

from eavekit import Refuse, i18n
from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from .ids import digest, new_key, now_ms
from .store import Comment, Review
from .text import clean_link, link_count, render
from .words import T

GONE, EMPTY = "已注销", render("（已删除）")  # i18n: 存进库里的，显示时再换
PINS = 3  # 一篇文章最多置顶几条
PATH = re.compile(r"/(?:[\w\-.%~\u4e00-\u9fff]+/)*")


def clean_path(path: str) -> str | None:
    """统一成以斜杠结尾的站内地址，/posts/a 和 /posts/a/ 算同一篇。"""
    path = path.split("?")[0].split("#")[0]
    path = path.removesuffix("index.html")
    path = path if path.endswith("/") else path + "/"
    return path if len(path) <= 300 and PATH.fullmatch(path) else None


def form_token(vault, path: str, now: int) -> str:
    return f"{now}.{vault.tag('form', f'{path}|{now}')}"


def form_age(vault, path: str, token: str, now: int) -> int | None:
    """表单打开了多少秒；签名不对返回 None。"""
    stamp, _, sign = token.partition(".")
    if not (stamp.isascii() and stamp.isdigit() and len(stamp) < 14):
        return None
    good = vault.tag("form", f"{path}|{int(stamp)}")
    return now - int(stamp) if hmac.compare_digest(good.encode(), sign.encode()) else None


def mail_of(vault, c: Comment) -> str:
    """访客留的邮箱。解不开的当没留，不能因为一条坏的整页都打不开。"""
    try:
        return vault.open("comments.mail", c.mail)
    except ValueError:
        return ""


def nick_of(c: Comment) -> str:
    return i18n.local(T("gone")) if c.nick == GONE else c.nick


def reasons(c: Comment) -> list[str]:
    """判成垃圾的理由，带着各种语言。以前存的只有中文。"""
    said = json.loads(c.said or "{}")
    return [i18n.again(x, said.get(x)) for x in c.reasons]


def why(c: Comment) -> list[str]:
    return i18n.local(reasons(c))


def kept(reasons: list[str]) -> dict:
    """存进库里的两列：中文，和别的语言。"""
    return {"reasons": [str(x) for x in reasons], "said": json.dumps({x: i18n.told(x) for x in reasons}, ensure_ascii=False) if reasons else None}


def public(c: Comment, replies: list | None = None) -> dict:
    html = render(i18n.local(T("removed"))) if c.html == EMPTY and not c.text else c.html
    out = {"id": c.id, "nick": nick_of(c), "avatar": c.avatar, "link": c.link, "html": html, "time": c.created, "owner": c.owner, "parent": c.parent_id, "pinned": c.pinned}
    return out if replies is None else {**out, "replies": replies}


class Eyes:
    """开了访客登录时，按正在看的人给每条加几样：是不是他的、是不是旧留言、改没改过、头像。"""

    def __init__(self, visitors, db: Session, who):
        self.visitors, self.db, self.me = visitors, db, who.id if who else ""

    def look(self, got: list[tuple[Comment, dict]]) -> None:
        faces = self.visitors.faces(self.db, [c.visitor_id for c, _ in got if c.visitor_id])
        for c, out in got:
            mine = bool(self.me) and c.visitor_id == self.me
            out |= {"mine": mine, "edited": c.edited, "face": faces.get(c.visitor_id, "")}
            out["old"] = not c.visitor_id and not c.owner and c.nick != GONE
            if mine:
                out["text"] = c.text  # 改的时候要原文

    def waiting(self, path: str) -> list[dict]:
        """他自己还没审的，只给他看。判成垃圾的也只说待审。"""
        if not self.me:
            return []
        mine = select(Comment).where(Comment.visitor_id == self.me, Comment.path == path, Comment.state.in_(("pending", "spam")))
        got = [(c, public(c)) for c in self.db.scalars(mine.order_by(Comment.created.desc()).limit(50))]
        self.look(got)
        return [out for _, out in got]


def older(before: str | None):
    """翻页位置是“时间.编号”，同一毫秒的评论也不会漏。"""
    stamp, _, last = (before or "").partition(".")
    if not (stamp.isascii() and stamp.isdigit() and len(stamp) < 16 and last.isascii() and last.isalnum()):
        return None
    return or_(Comment.created < int(stamp), and_(Comment.created == int(stamp), Comment.id < last))


def paged(db: Session, query, before: str | None, size: int) -> tuple[list[Comment], str | None]:
    where = older(before)
    if where is not None:
        query = query.where(where)
    rows = list(db.scalars(query.order_by(Comment.created.desc(), Comment.id.desc()).limit(size + 1)))
    more = len(rows) > size
    rows = rows[:size]
    return rows, f"{rows[-1].created}.{rows[-1].id}" if more else None


def visible():
    """公开，并且所在楼层也公开：楼主被隐藏时，下面的回复一起不显示。"""
    root = aliased(Comment)
    return and_(Comment.state == "public", ~exists().where(root.id == Comment.root_id, root.state != "public"))


def is_visible(db: Session, c: Comment) -> bool:
    return c.state == "public" and (not c.root_id or db.get(Comment, c.root_id).state == "public")


def read(db: Session, path: str, before: str | None, size: int, eyes: Eyes | None = None) -> dict:
    every = select(Comment).where(Comment.path == path, Comment.state == "public", Comment.root_id.is_(None))
    roots, after = paged(db, every.where(~Comment.pinned), before, size)
    if older(before) is None:  # 置顶的只放在第一页最前面
        roots = [*db.scalars(every.where(Comment.pinned).order_by(Comment.created.desc(), Comment.id.desc())), *roots]
    replies: dict[str, list] = {c.id: [] for c in roots}
    if roots:
        for r in db.scalars(select(Comment).where(Comment.root_id.in_(replies), Comment.state == "public").order_by(Comment.created, Comment.id)):
            replies[r.root_id].append(r)
    shown = {c.id: (c, public(c)) for c in (*roots, *(r for some in replies.values() for r in some))}
    if eyes:
        eyes.look(list(shown.values()))
    items = [{**shown[c.id][1], "replies": [shown[r.id][1] for r in replies[c.id]]} for c in roots]
    count = db.scalar(select(func.count()).select_from(Comment).where(Comment.path == path, visible()))
    return {"open": True, "count": count, "items": items, "next": after}


def counts(db: Session, paths: list[str]) -> dict[str, int]:
    found = dict(db.execute(select(Comment.path, func.count()).where(Comment.path.in_(paths), visible()).group_by(Comment.path)).all())
    return {p: found.get(p, 0) for p in paths}


def judge(db: Session, *, text: str, nick: str, trap: str, age: int | None, min_stay: int, ip_tag: str, but: str = "") -> list[str]:
    """返回像垃圾评论的理由，空列表表示没问题。"""
    why = []
    if trap:
        why.append(T("why.trap"))
    if age is None:
        why.append(T("why.sign"))
    elif age < min_stay:
        why.append(T("why.fast", n=max(age, 0)))
    if (links := link_count(text) + link_count(nick)) >= 3:
        why.append(T("why.links", n=links))
    same = select(Comment.id).where(Comment.text == text, Comment.created > now_ms() - 86_400_000, ~Comment.owner, Comment.id != but)
    if db.scalar(same.where(or_(Comment.ip_tag == ip_tag, func.length(Comment.text) > 20)).limit(1)):
        why.append(T("why.same"))
    return why


def approved():
    """人工通过过的。审阅后自动公开、还没有人看过的不算。"""
    return and_(Comment.state == "public", ~exists().where(Review.comment_id == Comment.id, Review.auto))


def create(db: Session, vault, *, path: str, parent: Comment | None, nick: str, mail: str, link: str, text: str,
           ip_tag: str, reasons: list[str], trust: bool, hold: bool = False) -> tuple[Comment, str]:
    mail, key = mail.strip().lower(), new_key()
    mail_tag = vault.tag("mail", mail) if mail else ""
    known = trust and mail_tag and db.scalar(select(Comment.id).where(Comment.mail_tag == mail_tag, Comment.ip_tag == ip_tag, approved()).limit(1))
    return add(db, key, path=path, parent=parent, nick=nick, mail=vault.seal("comments.mail", mail), mail_tag=mail_tag, avatar=vault.tag("face", f"{nick}|{mail}")[:16],
               link=clean_link(link), text=text, ip_tag=ip_tag, reasons=reasons, direct=bool(known) and not hold), key


def create_as(db: Session, vault, who, *, path: str, parent: Comment | None, text: str, ip_tag: str, reasons: list[str], trust: bool, hold: bool = False) -> Comment:
    """登录了的访客写的，名字和网址跟着账号走。站长点过免审的直接公开；放宽时，账号里有通过的也直接公开。"""
    known = who.trusted or trust and db.scalar(select(Comment.id).where(Comment.visitor_id == who.id, approved()).limit(1))
    return add(db, "", path=path, parent=parent, nick=who.name, avatar=vault.tag("face", who.id)[:16], link=clean_link(who.link),
               text=text, ip_tag=ip_tag, reasons=reasons, direct=bool(known) and not hold, visitor_id=who.id)


def add(db: Session, key: str, *, path: str, parent: Comment | None, text: str, reasons: list[str], direct: bool, **more) -> Comment:
    row = Comment(
        path=path, parent_id=parent.id if parent else None, root_id=(parent.root_id or parent.id) if parent else None,
        text=text, html=render(text), state="spam" if reasons else "public" if direct else "pending", key_hash=digest(key) if key else "", **kept(reasons), **more)
    db.add(row)
    db.flush()
    return row


def redo(c: Comment, text: str, reasons: list[str]) -> None:
    """访客改自己的一条，改过的都要重新审，免审的人也一样。"""
    c.text, c.html, c.edited, c.updated = text, render(text), True, now_ms()
    c.reasons, c.said = kept(reasons).values()
    c.state, c.pinned = "spam" if reasons else "pending", False


def farewell(db: Session, pid: str, how: str) -> None:
    """注销的人的留言。keep 是去掉名字留下话；delete 是都删掉，有别人回复的只留个空位，不连累别人。"""
    blank = dict(nick=GONE, avatar="", link="", mail="", mail_tag="", ip_tag="", key_hash="", visitor_id="")
    quick = {"synchronize_session": False}
    if how == "keep":
        db.execute(update(Comment).where(Comment.visitor_id == pid).values(**blank), execution_options=quick)
        return
    child = aliased(Comment)
    lonely = select(Comment.id).where(Comment.visitor_id == pid, ~exists().where(or_(child.parent_id == Comment.id, child.root_id == Comment.id)))
    while ids := list(db.scalars(lonely.limit(500))):  # 自己回自己的，从最里面一层层往外删
        db.execute(delete(Review).where(Review.comment_id.in_(ids)), execution_options=quick)
        db.execute(delete(Comment).where(Comment.id.in_(ids)), execution_options=quick)
    db.execute(delete(Review).where(Review.comment_id.in_(select(Comment.id).where(Comment.visitor_id == pid))), execution_options=quick)
    empty = dict(text="", html=EMPTY, reasons=[], said=None, edited=False)
    db.execute(update(Comment).where(Comment.visitor_id == pid).values(**blank, **empty), execution_options=quick)


def answer(db: Session, to: Comment, text: str, owner_name: str) -> Comment:
    row = Comment(path=to.path, parent_id=to.id, root_id=to.root_id or to.id, nick=owner_name, avatar="owner", text=text, html=render(text), state="public", owner=True)
    db.add(row)
    db.flush()
    return row


def pin(db: Session, c: Comment, on: bool) -> None:
    if on and (c.root_id or c.state != "public"):
        raise Refuse(T("pin.only"), 409)
    others = select(func.count()).select_from(Comment).where(Comment.path == c.path, Comment.pinned, Comment.state == "public", Comment.id != c.id)
    if on and db.scalar(others) >= PINS:
        raise Refuse(T("pin.most", n=PINS), 409)
    c.pinned = on


def edit(c: Comment, text: str) -> None:
    """只改站长自己写的，访客的话不能替他改。"""
    if not c.owner:
        raise Refuse(T("edit.own"), 409)
    c.text, c.html, c.updated = text, render(text), now_ms()


def matching(vault, words: str):
    """搜昵称和正文；写的是完整邮箱，就找这个人留过的。邮箱在库里是加密的，只能整个比。"""
    if "@" in words:
        return or_(Comment.mail_tag == vault.tag("mail", words.lower()), Comment.text.icontains(words, autoescape=True))
    return or_(Comment.nick.icontains(words, autoescape=True), Comment.text.icontains(words, autoescape=True), Comment.path.icontains(words, autoescape=True))


def move(c: Comment, state: str) -> None:
    if state == "deleted" and c.state != "deleted":
        c.was = c.state
    c.state, c.updated = state, now_ms()


def sweep(db: Session, trash_days: int, ip_tag_days: int) -> None:
    """到期清理：回收站、IP 指纹、一年没有新回复的邮箱。"""
    now, day = now_ms(), 86_400_000
    gone = list(db.scalars(select(Comment.id).where(Comment.state == "deleted", Comment.updated < now - trash_days * day)))
    db.execute(update(Comment).where(Comment.parent_id.in_(gone)).values(parent_id=None))  # SQLite 默认不管外键，自己来
    db.execute(delete(Comment).where(or_(Comment.root_id.in_(gone), Comment.id.in_(gone))))
    db.execute(update(Comment).where(Comment.ip_tag != "", Comment.created < now - ip_tag_days * day).values(ip_tag=""))
    busy = select(func.coalesce(Comment.root_id, Comment.id).label("id")).where(Comment.created > now - 365 * day).distinct().subquery()
    quiet = update(Comment).where(Comment.mail != "", func.coalesce(Comment.root_id, Comment.id).not_in(select(busy.c.id))).values(mail="", mail_tag="")
    db.execute(quiet, execution_options={"synchronize_session": False})
