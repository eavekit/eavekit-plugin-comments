"""审阅的安排：发表时先看关键词，要问 AI 或外部服务的排队，由后台任务去问，问完再改评论的状态。

访客提交时不等外面。问不成的一律留在待审核。人工动过的评论，迟到的结论不算。"""
import hashlib
import logging
import time

from eavekit import i18n
from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.orm import Session

from . import judges
from .ids import now_ms
from .net import Failed
from .notice import Notice
from .service import kept
from .store import Comment, Review
from .words import T

log = logging.getLogger("eavekit.comments")
TASK = "审阅评论"  # i18n: 定时任务的名字，不能改
MINUTE, DAY = 60_000, 86_400_000
LATE = 10 * MINUTE  # 排了这么久还没问成，就不问了
TURN = 45  # 一次任务做这么多秒就歇，剩下的下一轮接着做，不一直占着后台线程


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def find(host, *texts: str) -> list[str]:
    """命中的关键词，没启用是空。"""
    return judges.hits(host.setting("comments_words"), *texts) if host.setting("comments_words_on") else []


def found(words: list[str]) -> str:
    return T("why.words", words=words[:5])


def asks(host) -> list[str]:
    """现在启用了哪几种要连外面的，按先后。"""
    return [by for by in ("ai", "hook") if host.setting(f"comments_{by}")]


# ---------------- 发表、编辑和人工处理时 ----------------

def begin(db: Session, host, c: Comment, words: list[str]) -> bool:
    """新写的或改过的一条，定下怎么审。要排队去问的返回真。"""
    row = db.get(Review, c.id)
    wait = c.state == "pending" and not words and bool(asks(host))
    if not (row or words or wait):
        return False
    if not row:
        db.add(row := Review(comment_id=c.id))
    now = now_ms()
    row.digest, row.version, row.queued, row.due, row.auto, row.failed = digest(c.text), c.updated, now, now, False, False
    row.state, row.by, row.verdict, row.why, row.said = "wait" if wait else "done", "", "", "", None
    if words:
        why = found(words)
        row.by, row.verdict, row.why, row.said = "words", "spam" if c.state == "spam" else "hold", str(why), i18n.told(why)
    db.flush()
    return wait


def by_hand(db: Session, c: Comment) -> None:
    """人工定过的：还没问完的不等了，也不再算自动公开的。"""
    db.flush()  # 先写评论再写这张表，和后台任务的先后一致，不会互相等
    db.execute(update(Review).where(Review.comment_id == c.id, Review.state == "wait").values(state="done"), execution_options={"synchronize_session": False})
    db.execute(update(Review).where(Review.comment_id == c.id, Review.auto).values(auto=False), execution_options={"synchronize_session": False})


def cards(db: Session, rows: list[Comment]) -> dict[str, dict]:
    """给审核页看的。正文改过而没有重新审阅的，旧结论不显示。"""
    texts, out = {c.id: c.text for c in rows}, {}
    for r in db.scalars(select(Review).where(Review.comment_id.in_(texts)).execution_options(populate_existing=True)):
        if r.digest == digest(texts[r.comment_id]) and (r.by or r.state == "wait"):
            out[r.comment_id] = {"state": r.state, "by": r.by, "verdict": r.verdict, "failed": r.failed, "auto": r.auto, "why": i18n.local(i18n.again(r.why, r.said))}
    return out


# ---------------- 后台任务 ----------------

def run(kit, db: Session) -> None:
    """一条条去问。连外面的时候不占数据库连接，也不开着事务。"""
    until = time.monotonic() + TURN
    while time.monotonic() < until:
        now = now_ms()
        todo = select(Review.comment_id, Review.version, Review.queued, Review.due).where(Review.state == "wait", Review.due <= now)
        row = db.execute(todo.order_by(Review.due).limit(1)).first()
        if not row:
            return
        step(kit, db, *row)


def step(kit, db: Session, cid: str, version: int, queued: int, due: int) -> None:
    host, now = kit.host, now_ms()
    seconds, ways = host.setting("comments_review_timeout"), asks(host)
    used = db.scalar(select(func.sum(Review.calls)).where(Review.called > now - DAY)) or 0
    late, full = now - queued > LATE, used + len(ways) > host.setting("comments_review_daily")
    go = bool(ways) and not late and not full
    text = db.scalar(select(Comment.text).where(Comment.id == cid, Comment.state == "pending", Comment.updated == version))
    # 占住这一条。几个进程同时来，只有一个改得动；做到一半断了，过了 due 会再来
    mine = update(Review).where(Review.comment_id == cid, Review.state == "wait", Review.version == version, Review.due == due)
    if text is None:
        db.execute(mine.values(state="done"))
        db.commit()
        return
    took = {"due": now + len(ways) * (seconds + 20) * 1000 + MINUTE}
    if go:
        took |= {"called": now, "calls": Review.calls + len(ways)}
    got = db.execute(mine.values(**took), execution_options={"synchronize_session": False}).rowcount
    db.commit()
    if got != 1:
        return
    by, verdict, why, failed = ways[0] if ways else "", "hold", "", True
    if go:
        for by in ways:
            verdict, why, failed = ask(host, by, text, seconds)
            if verdict != "pass":
                break  # 已经要人看了，不用再发给下一家
    elif late or full:
        why = T("ask.late") if late else T("ask.full")
    settle(kit, db, cid, version, by, verdict, why, failed)


def ask(host, by: str, text: str, seconds: int) -> tuple[str, str, bool]:
    """问一家，返回结论、理由、是不是没问成。"""
    get = lambda key: host.setting(f"comments_{by}_{key}")
    try:
        if by == "ai":
            said = judges.ask_ai(text, kind=get("kind"), url=get("url"), model=get("model"), key=get("key"), lang=host.languages[0], seconds=seconds)
        else:
            said = judges.ask_hook(text, url=get("url"), key=get("key"), seconds=seconds)
        return *said, False
    except Failed as e:
        return "hold", e.why, True
    except Exception as e:  # noqa: BLE001  审阅出什么错都不能卡住评论
        log.error("审阅评论出错：%s", type(e).__name__)  # 只记种类，内容里可能有评论或密钥
        return "hold", T("ask.odd"), True


def settle(kit, db: Session, cid: str, version: int, by: str, verdict: str, why: str, failed: bool) -> None:
    """记下结论，改状态。这期间人工处理过、访客改过或撤回了的，什么也不动。"""
    host = kit.host
    auto = bool(by) and verdict == "pass" and host.setting("comments_review_publish") and host.setting("comments") in ("review", "trust")
    state, more = "public" if auto else "spam" if verdict == "spam" else "pending", {}
    if state == "spam":
        more = kept([T("why.ai" if by == "ai" else "why.hook", why=why or T("ask.silent"))])
    change = update(Comment).where(Comment.id == cid, Comment.state == "pending", Comment.updated == version)
    done = update(Review).where(Review.comment_id == cid, Review.state == "wait", Review.version == version)
    quick = {"synchronize_session": False}
    if db.execute(change.values(state=state, updated=version if state == "pending" else now_ms(), **more), execution_options=quick).rowcount != 1:
        db.execute(done.values(state="done"), execution_options=quick)
        db.commit()
        return
    db.execute(done.values(state="done", by=by, verdict=verdict if by else "", failed=failed and bool(by), auto=auto, why=str(why), said=i18n.told(why)), execution_options=quick)
    notice, c = Notice(kit), db.get(Comment, cid, populate_existing=True)
    if by:
        host.audit(db, None, "comment.review", cid, f"{by} {'failed' if failed else verdict} {state}")
    notice.arrived(db, c, edited=c.edited)
    notice.settle(db, c)
    db.commit()


# ---------------- 清理和自查 ----------------

def sweep(db: Session) -> None:
    """评论没了的，审阅记录也删掉。"""
    db.execute(delete(Review).where(~exists().where(Comment.id == Review.comment_id)), execution_options={"synchronize_session": False})


def troubles(db: Session, host) -> dict[str, str]:
    """最近三次都没问成，就提醒一声。评论照常收，只是都要人看。"""
    if not asks(host):
        return {}
    last = db.scalars(select(Review).where(Review.called > now_ms() - DAY, Review.state == "done", Review.by.in_(("ai", "hook"))).order_by(Review.called.desc()).limit(3)).all()
    if len(last) < 3 or not all(r.failed for r in last):
        return {}
    return {"comments review": T("warn.review", why=i18n.again(last[0].why, last[0].said))}
