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
    version = "0.3.5"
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
        Setting("comments", "评论开关", "review", "off 关闭，review 全部先审后发，trust 通过过的人直接发。写成别的都当关掉"),
        Setting("comments_login", "必须登录才能写", False, "开访客登录时一起打开。开着而访客登录用不了时，谁也不能留言，不会退回成不登录就能写", careful=True),
        Setting("comments_sites", "网站地址", "", "只收从这些网站发来的评论，逗号隔开，第一个用来拼文章链接", careful=True),
        Setting("comments_page", "审核页的地址", "", "放在新评论的通知里"),
        Setting("comments_api", "接口的公开地址", "", "退订链接用，比如 https://admin.example.com，后面不带斜杠", careful=True),
        Setting("comments_owner", "站长回复时的名字", "站长", "访客不能用这个昵称"),
        Setting("comments_reserved", "另外不许用的昵称", "", "逗号隔开"),
        Setting("comments_page_size", "一页几条", 20, "1 到 100", least=1, most=100),
        Setting("comments_min_stay", "最少停留几秒", 3, "打开页面不到这么久就发的，当成垃圾，0 到 600", least=0, most=600),
        Setting("comments_per_visitor", "一个访客最多发几条", 5, "在下面说的一段时间里，0 到 1000", least=0, most=1000),
        Setting("comments_per_site", "全站最多收几条", 30, "在下面说的一段时间里，0 到 10000", least=0, most=10_000),
        Setting("comments_window", "一段时间是几秒", 600, "1 到 2592000，也就是 30 天", least=1, most=2_592_000),
        Setting("comments_trash_days", "删掉的留几天", 7, "0 到 3650", least=0, most=3650),
        Setting("comments_tag_days", "IP 指纹留几天", 30, "0 到 3650", least=0, most=3650),
    )
    # 框架会给老表补列，索引要自己补
    migrations = (Migration("visitor_index", visitor_index),)
    tasks = (Task("清理评论", "sweep", 1440), Task("处理注销的人的留言", "catch_up", 10))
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
        return {"comments login": "设了必须登录才能留言，但访客登录没启动或没开，现在谁也不能留言"} if shut else {}

    def sweep(self, db):
        host = self.kit.host
        service.sweep(db, host.setting("comments_trash_days"), host.setting("comments_tag_days"))
        db.commit()
