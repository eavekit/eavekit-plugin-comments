"""评论：访客写，站长审核。装了访客登录就要先登录。声明和接线放这里。"""

from eavekit import Migration, Permission, Plugin, Setting, Task
from sqlalchemy import func, inspect, select

from . import review, service
from .api import build
from .notice import Notice
from .store import Base, Comment
from .words import T


def visitor_index(db):
    """没有才建。"""
    if "ix_comments_visitor" not in {i["name"] for i in inspect(db.connection()).get_indexes("comments")}:
        next(i for i in Comment.__table__.indexes if i.name == "ix_comments_visitor").create(db.connection())


class Comments(Plugin):
    name = "comments"
    title = "评论"
    protocol = "0.1"
    version = "0.4.0"
    project = "eavekit/eavekit-plugin-comments"
    tags = ("网站", "访客")
    depends = ("eavekit/eavekit-plugin-safety >=0.1,<0.2",)
    suggests = ("eavekit/eavekit-plugin-mail >=0.2,<0.3", "eavekit/eavekit-plugin-visitor >=0.1.1,<0.2")
    needs = ("vault", "safety", "people")
    uses = ("mail", "visitor")
    metadata = Base.metadata
    sealed = (("comments", "mail", "comments.mail"),)
    permissions = (Permission("comments:manage", T("perm.manage"), T("plugin.title")),)
    settings = (
        Setting("comments", T("set.on"), "review", T("set.on.help")),
        Setting("comments_login", T("set.login"), False, T("set.login.help"), careful=True),
        Setting("comments_sites", T("set.sites"), "", T("set.sites.help"), careful=True),
        Setting("comments_page", T("set.page"), "", T("set.page.help")),
        Setting("comments_api", T("set.api"), "", T("set.api.help"), careful=True),
        Setting("comments_owner", T("set.owner"), "站长", T("set.owner.help")),  # i18n: 存下来的值
        Setting("comments_reserved", T("set.reserved"), "", T("set.reserved.help")),
        Setting("comments_page_size", T("set.size"), 20, T("set.size.help"), least=1, most=100),
        Setting("comments_min_stay", T("set.stay"), 3, T("set.stay.help"), unit=T("unit.seconds"), least=0, most=600),
        Setting("comments_per_visitor", T("set.each"), 5, T("set.each.help"), least=0, most=1000),
        Setting("comments_per_site", T("set.all"), 30, T("set.all.help"), least=0, most=10_000),
        Setting("comments_window", T("set.window"), 600, T("set.window.help"), unit=T("unit.seconds"), least=1, most=2_592_000),
        Setting("comments_trash_days", T("set.trash"), 7, T("set.long.help"), unit=T("unit.days"), least=0, most=3650),
        Setting("comments_tag_days", T("set.tag"), 30, T("set.long.help"), unit=T("unit.days"), least=0, most=3650),
        Setting("comments_words_on", T("set.words.on"), False, T("set.words.on.help")),
        Setting("comments_words", T("set.words"), "", T("set.words.help"), many=True),
        Setting("comments_words_to", T("set.words.to"), "hold", T("set.words.to.help"), choices=("hold", "spam"), labels={"hold": T("to.hold"), "spam": T("to.spam")}),
        Setting("comments_ai", T("set.ai"), False, T("set.ai.help"), careful=True),
        Setting("comments_ai_kind", T("set.ai.kind"), "openai", T("set.ai.kind.help"), choices=("openai", "anthropic"),
                labels={"openai": T("kind.openai"), "anthropic": T("kind.anthropic")}),
        Setting("comments_ai_url", T("set.ai.url"), "", T("set.ai.url.help"), careful=True),
        Setting("comments_ai_model", T("set.ai.model"), "", T("set.ai.model.help")),
        Setting("comments_ai_key", T("set.ai.key"), "", T("set.ai.key.help"), secret=True, careful=True),
        Setting("comments_hook", T("set.hook"), False, T("set.hook.help"), careful=True),
        Setting("comments_hook_url", T("set.hook.url"), "", T("set.hook.url.help"), careful=True),
        Setting("comments_hook_key", T("set.hook.key"), "", T("set.hook.key.help"), secret=True, careful=True),
        Setting("comments_review_publish", T("set.publish"), False, T("set.publish.help"), careful=True),
        Setting("comments_review_timeout", T("set.timeout"), 20, T("set.timeout.help"), unit=T("unit.seconds"), least=5, most=60),
        Setting("comments_review_daily", T("set.daily"), 200, T("set.daily.help"), least=0, most=10_000),
    )
    # 框架会给老表补列，索引要自己补
    migrations = (Migration("visitor_index", visitor_index),)
    tasks = (Task("清理评论", "sweep", 1440, title=T("task.sweep")), Task("处理已注销访客的评论", "catch_up", 10, title=T("task.catch")),
             Task(review.TASK, "review", 1, title=T("task.review")))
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
        return {**({"comments login": T("warn.login")} if shut else {}), **review.troubles(db, host)}

    def review(self, db) -> None:
        review.run(self.kit, db)

    def sweep(self, db):
        host = self.kit.host
        service.sweep(db, host.setting("comments_trash_days"), host.setting("comments_tag_days"))
        review.sweep(db)
        db.commit()
