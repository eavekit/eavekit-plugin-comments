"""评论：访客不用注册就能发，站长审核。声明和接线放这里。"""

from eavekit import Permission, Plugin, Setting, Task
from sqlalchemy import func, select

from . import service
from .api import build
from .store import Base, Comment


class Comments(Plugin):
    name = "comments"
    title = "评论"
    protocol = "0.1"
    version = "0.2.2"
    needs = ("vault", "safety", "people")
    uses = ("mail",)
    metadata = Base.metadata
    permissions = (Permission("comments:manage", "审核和回复评论", "评论"),)
    settings = (
        Setting("comments", "评论开关", "review", "off 关闭，review 全部先审后发，trust 通过过的人直接发。写成别的都当关掉"),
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
    tasks = (Task("清理评论", "sweep", 1440),)
    slots = {"menu.badge": "waiting"}

    def routers(self):
        return [build(self.kit)]

    def waiting(self, db, user) -> int:
        """菜单上的数字：几条待审。"""
        if not self.kit.host.can(user, "comments:manage"):
            return 0
        return db.scalar(select(func.count()).select_from(Comment).where(Comment.state == "pending"))

    def sweep(self, db):
        host = self.kit.host
        service.sweep(db, host.setting("comments_trash_days"), host.setting("comments_tag_days"))
        db.commit()
