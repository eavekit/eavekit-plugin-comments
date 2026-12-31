"""评论：访客写，站长审核。装了访客登录就要先登录。声明和接线放这里。"""

from eavekit import Migration, Permission, Plugin, Setting, Task
from sqlalchemy import func, inspect, select

from . import service
from .api import build
from .notice import Notice
from .store import Base, Comment


def visitor_index(db):
    """没有才建。"""
    if "ix_comments_visitor" not in {i["name"] for i in inspect(db.connection()).get_indexes("comments")}:
        next(i for i in Comment.__table__.indexes if i.name == "ix_comments_visitor").create(db.connection())


class Comments(Plugin):
    name = "comments"
    title = "评论"
    protocol = "0.1"
    version = "0.3.7"
    project = "eavekit/eavekit-plugin-comments"
    tags = ("网站", "访客")
    depends = ("eavekit/eavekit-plugin-safety >=0.1,<0.2",)
    suggests = ("eavekit/eavekit-plugin-mail >=0.2,<0.3", "eavekit/eavekit-plugin-visitor >=0.1.1,<0.2")
    needs = ("vault", "safety", "people")
    uses = ("mail", "visitor")
    metadata = Base.metadata
    sealed = (("comments", "mail", "comments.mail"),)
    permissions = (Permission("comments:manage", "审核和回复评论", "评论"),)
    settings = (
        Setting("comments", "评论开关", "review", "off 关闭；review 全部审核后公开；trust 曾通过审核的访客免审核。其他值视为关闭"),
        Setting("comments_login", "登录后才能评论", False, "启用访客登录时一并启用。启用后如果访客登录不可用，所有人都无法评论，不会自动改为免登录评论", careful=True),
        Setting("comments_sites", "网站地址", "", "只接收来自这些网站的评论，多个用逗号分隔；第一个用于生成文章链接", careful=True),
        Setting("comments_page", "审核页地址", "", "用于新评论通知"),
        Setting("comments_api", "公开接口地址", "", "用于生成退订链接，例如 https://admin.example.com，末尾不带斜杠", careful=True),
        Setting("comments_owner", "站长回复名称", "站长", "访客不能使用此昵称"),
        Setting("comments_reserved", "保留昵称", "", "多个用逗号分隔"),
        Setting("comments_page_size", "每页评论数", 20, "1 到 100", least=1, most=100),
        Setting("comments_min_stay", "最短停留时间", 3, "打开页面后在此时间内提交的评论视为垃圾评论，0 到 600", unit="秒", least=0, most=600),
        Setting("comments_per_visitor", "单个访客评论上限", 5, "在“限频周期”内，0 到 1000", least=0, most=1000),
        Setting("comments_per_site", "全站评论上限", 30, "在“限频周期”内，0 到 10000", least=0, most=10_000),
        Setting("comments_window", "限频周期", 600, "1 到 2592000（30 天）", unit="秒", least=1, most=2_592_000),
        Setting("comments_trash_days", "已删除评论保留天数", 7, "0 到 3650", unit="天", least=0, most=3650),
        Setting("comments_tag_days", "IP 指纹保留天数", 30, "0 到 3650", unit="天", least=0, most=3650),
    )
    # 框架会给老表补列，索引要自己补
    migrations = (Migration("visitor_index", visitor_index),)
    tasks = (Task("清理评论", "sweep", 1440), Task("处理已注销访客的评论", "catch_up", 10))
    slots = {"menu.badge": "waiting", "monitor.checks": "troubles"}
    on = {"visitor.purged": "farewell"}

    def routers(self):
        return [build(self.kit)]

    def waiting(self, db, user) -> int:
        """菜单上的数字：几条待审。"""
        if not self.kit.host.can(user, "comments:manage"):
            return 0
        return db.scalar(select(func.count()).select_from(Comment).where(Comment.state == "pending"))

    def farewell(self, db, pid: str, how: str) -> None:
        """有访客注销了，跟着那边的事务一起提交。"""
        Notice(self.kit).farewell(db, pid)
        service.farewell(db, pid, how)

    def catch_up(self, db) -> None:
        """注销时评论没启动的，听不到事件，在这里补上。"""
        visitors = self.kit.service("visitor")
        if not visitors:
            return
        ids = db.scalars(select(Comment.visitor_id).where(Comment.visitor_id != "").distinct()).all()
        for pid, how in visitors.gone(db, ids).items():
            self.farewell(db, pid, how)
        db.commit()

    def troubles(self, db) -> dict[str, str]:
        host, it = self.kit.host, self.kit.service("visitor")
        shut = host.setting("comments") in ("review", "trust") and host.setting("comments_login") and not (it and it.on)
        return {"comments login": "已设置登录后才能评论，但访客登录未启用，目前所有人都无法评论"} if shut else {}

    def sweep(self, db):
        host = self.kit.host
        service.sweep(db, host.setting("comments_trash_days"), host.setting("comments_tag_days"))
        db.commit()
