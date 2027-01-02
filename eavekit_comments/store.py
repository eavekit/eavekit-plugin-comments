from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, Text, false
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .ids import new_id, now_ms


class Base(DeclarativeBase):
    type_annotation_map = {int: BigInteger}


class Comment(Base):
    """评论。邮箱加密，IP 只存指纹，到期清掉"""
    __tablename__ = "comments"
    __table_args__ = (Index("ix_comments_page", "path", "state", "root_id", "created"), Index("ix_comments_queue", "state", "created"),
                      Index("ix_comments_visitor", "visitor_id"))

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    legacy_id: Mapped[str | None] = mapped_column(String(64), unique=True)  # Twikoo 的编号，重复导入靠它去重
    path: Mapped[str] = mapped_column(String(300))
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("comments.id", ondelete="SET NULL"), index=True)
    root_id: Mapped[str | None] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"), index=True)
    nick: Mapped[str] = mapped_column(String(40))
    mail: Mapped[str] = mapped_column(Text, default="")  # 加密
    mail_tag: Mapped[str] = mapped_column(String(32), default="")
    avatar: Mapped[str] = mapped_column(String(32))
    link: Mapped[str] = mapped_column(String(300), default="")
    text: Mapped[str] = mapped_column(Text)
    html: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(10))  # pending public spam deleted
    was: Mapped[str] = mapped_column(String(10), default="")  # 删除前的状态，恢复时用
    owner: Mapped[bool] = mapped_column(default=False)
    reasons: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    said: Mapped[str | None] = mapped_column(Text)  # reasons 的其他语言，见 service.kept
    ip_tag: Mapped[str] = mapped_column(String(32), default="")
    key_hash: Mapped[str] = mapped_column(String(64), default="")  # 访客删自己评论的凭据
    told: Mapped[bool] = mapped_column(default=False)  # 通知过被回复的人
    pinned: Mapped[bool] = mapped_column(default=False, server_default=false())  # 置顶，只有楼主那一层能置
    visitor_id: Mapped[str] = mapped_column(String(32), default="", server_default="")  # 登录了的访客写的，空的是旧留言和站长的
    edited: Mapped[bool] = mapped_column(default=False, server_default=false())  # 访客自己改过
    created: Mapped[int] = mapped_column(default=now_ms)
    updated: Mapped[int] = mapped_column(default=now_ms)
