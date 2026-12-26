"""假的访客登录：请求头 x-who 写着是谁。"""
from types import SimpleNamespace

from eavekit import Plugin, Refuse


class People:
    def __init__(self):
        self.on, self.all, self.muted, self.left = True, {}, [], {}

    def add(self, pid, name, mail="", trusted=False):
        self.all[pid] = SimpleNamespace(id=pid, name=name, link="https://example.com/me", way="mail", trusted=trusted, mail=mail, blocked=False)

    def who(self, db, request):
        got = self.all.get(request.headers.get("x-who"))
        if got and got.blocked:
            raise Refuse("已停用", 403)
        return got

    def must(self, db, request):
        if not (got := self.who(db, request)):
            raise Refuse("请先登录", 401)
        return got

    def hold(self, db, pid):
        return pid not in self.left

    def gone(self, db, ids):
        return {pid: self.left[pid] for pid in ids if pid in self.left}

    def mail_of(self, db, pid):
        return self.all[pid].mail if self.on and pid in self.all and pid not in self.muted else ""

    def mute(self, db, pid):
        self.muted.append(pid)

    def faces(self, db, ids):
        return {pid: f"/v1/visitor/face/{pid}" for pid in ids if pid == "a"}

    def cards(self, db, ids):
        return {pid: {"id": pid, "way": "mail", "trusted": self.all[pid].trusted} for pid in ids if pid in self.all}


class Visitors(Plugin):
    name, protocol, provides, emits = "visitor", "0.1", ("visitor",), ("visitor.purged",)

    def setup(self, kit):
        kit.provide("visitor", People())
