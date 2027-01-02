"""评论的通知：新评论告诉能审核的人，有人回复就发信告诉被回复的访客。"""
import hmac

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from .service import is_visible, mail_of
from .store import Comment
from .words import T

WAIT = 5  # 公开后等几分钟再通知，站长点错了还来得及撤


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" for line in text[:500].split("\n")) + ("……" if len(text) > 500 else "")


class Notice:
    def __init__(self, kit):
        self.kit, self.host = kit, kit.host

    @property
    def vault(self):
        return self.kit.service("vault")

    @property
    def site(self) -> str:
        return self.host.setting("comments_sites").split(",")[0].strip()

    def sign(self, cid: str) -> str:
        return self.vault.tag("unsubscribe", cid)

    def arrived(self, db: Session, c: Comment, edited: bool = False) -> None:
        """访客发了新评论，或者改了一条。垃圾不提醒。"""
        if c.state != "spam":
            said = T("note.text", nick=c.nick, state=c.state, where=f"{self.site}{c.path}", edited="yes" if edited else "no", quote=_quote(c.text))
            self.host.notify(db, self.host.who_can(db, "comments:manage"), "comments", T("note.edited") if edited else T("note.new"), said, self.host.setting("comments_page"))

    def settle(self, db: Session, c: Comment) -> None:
        """状态变了以后调：公开了就通知被回复的人，没来得及发又撤回去的就不发了。"""
        mail, key = self.kit.service("mail"), f"reply {c.id}"
        if not mail:
            return
        if c.state != "public":
            if c.told and mail.cancel(db, key):
                c.told = False
            return
        if not self.host.setting("comments_api"):  # 给不出退订链接就不发
            return
        to = db.get(Comment, c.parent_id) if c.parent_id and not c.told else None
        address = self.address(db, to) if to and not self.same(to, c) and is_visible(db, to) else ""
        if address:
            text = T("mail.text", to=to.nick, nick=c.nick, yours=_quote(to.text), theirs=_quote(c.text), link=f"{self.site}{c.path}")
            stop = f"{self.host.setting('comments_api')}/v1/unsubscribe/{to.id}/{self.sign(to.id)}"
            mail.later(db, key, address, T("mail.title", nick=c.nick), text, minutes=WAIT, stop=stop)
            c.told = True

    def address(self, db: Session, to: Comment) -> str:
        """回复通知发到哪里。登录了写的问账号，不然看当时留的。"""
        if to.visitor_id:
            visitors = self.kit.service("visitor")
            return visitors.mail_of(db, to.visitor_id) if visitors else ""
        return mail_of(self.vault, to) if to.mail else ""

    @staticmethod
    def same(a: Comment, b: Comment) -> bool:
        """自己回自己的，不用通知。"""
        return a.visitor_id == b.visitor_id if a.visitor_id or b.visitor_id else a.mail_tag == b.mail_tag

    def changed(self, db: Session, c: Comment) -> None:
        """正文改了：信还没寄出去的，换成新的再寄。"""
        mail = self.kit.service("mail")
        if mail and c.told and mail.cancel(db, f"reply {c.id}"):
            c.told = False
            self.settle(db, c)

    def farewell(self, db: Session, pid: str) -> None:
        """有访客注销，还没寄出去的都撤下：他写的回复，和写给他的。"""
        if mail := self.kit.service("mail"):
            his = select(Comment.id).where(Comment.visitor_id == pid)
            for cid in db.scalars(select(Comment.id).where(Comment.told, or_(Comment.visitor_id == pid, Comment.parent_id.in_(his)))):
                mail.cancel(db, f"reply {cid}")

    def unsubscribe(self, db: Session, cid: str, sign: str) -> str:
        """删掉这个人留在所有评论里的邮箱；登录了写的，关掉账号的通知。返回给他看的话，链接不对是空。"""
        if not hmac.compare_digest(self.sign(cid).encode(), sign.encode()):
            return ""
        row = db.get(Comment, cid)
        if row and row.visitor_id and (visitors := self.kit.service("visitor")):
            visitors.mute(db, row.visitor_id)
            return T("stopped")
        if row and row.mail_tag:
            db.execute(update(Comment).where(Comment.mail_tag == row.mail_tag).values(mail="", mail_tag=""))
        return T("stopped.guest")
