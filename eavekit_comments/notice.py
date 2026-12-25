"""评论的通知：新评论告诉能审核的人，有人回复就发信告诉被回复的访客。"""
import hmac

from sqlalchemy import update
from sqlalchemy.orm import Session

from .service import is_visible, mail_of
from .store import Comment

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

    def arrived(self, db: Session, c: Comment) -> None:
        """访客发了新评论。垃圾不提醒。"""
        if c.state != "spam":
            waiting = "待审" if c.state == "pending" else "已公开"
            said = f"{c.nick}（{waiting}）在 {self.site}{c.path} 说：\n{_quote(c.text)}"
            self.host.notify(db, self.host.who_can(db, "comments:manage"), "comments", "网站有新评论", said, self.host.setting("comments_page"))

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
        if to and to.mail and to.mail_tag != c.mail_tag and is_visible(db, to):
            text = f"{to.nick}，你好：\n\n{c.nick} 回复了你的评论。\n\n你说：\n{_quote(to.text)}\n\n{c.nick} 说：\n{_quote(c.text)}\n\n原文：{self.site}{c.path}"
            stop = f"{self.host.setting('comments_api')}/v1/unsubscribe/{to.id}/{self.sign(to.id)}"
            mail.later(db, key, mail_of(self.vault, to), f"{c.nick} 回复了你的评论", text, minutes=WAIT, stop=stop)
            c.told = True

    def changed(self, db: Session, c: Comment) -> None:
        """正文改了：信还没寄出去的，换成新的再寄。"""
        mail = self.kit.service("mail")
        if mail and c.told and mail.cancel(db, f"reply {c.id}"):
            c.told = False
            self.settle(db, c)

    def unsubscribe(self, db: Session, cid: str, sign: str) -> bool:
        """删掉这个人留在所有评论里的邮箱。链接不对返回假。"""
        if not hmac.compare_digest(self.sign(cid).encode(), sign.encode()):
            return False
        row = db.get(Comment, cid)
        if row and row.mail_tag:
            db.execute(update(Comment).where(Comment.mail_tag == row.mail_tag).values(mail="", mail_tag=""))
        return True
