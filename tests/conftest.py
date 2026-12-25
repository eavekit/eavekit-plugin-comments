"""一个假的站点。默认用 SQLite，EAVEKIT_TEST_DB 指到 PostgreSQL 的空库就换成它，会清空那个库的 public。"""

import os

import pytest
from eavekit import Host, Kit
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.testclient import TestClient
from safe import Safe
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from eavekit_comments import Comments

PG = os.environ.get("EAVEKIT_TEST_DB")
# 能力由假的站点自己给，和真站点在 site.toml 里写 [replace] 一样
OURS = {"eavekit/eavekit-plugin-safety": "site"}


class Me:
    id = 1

    def __init__(self, perms=()):
        self.perms = set(perms)


SITE = "https://www.example.com"
EASY = {"comments_sites": SITE, "comments_page": "https://admin.example.com/#comments", "comments_api": "https://admin.example.com",
        "comments_min_stay": 0, "comments_per_visitor": 100, "comments_per_site": 1000}  # 测试一口气发很多条，别被限频拦下


class Site(Host):
    """请求头 x-can 写着有哪些权限，不带就是没登录。"""

    capabilities = frozenset({"people"})

    def __init__(self, folder):
        # 只有一个连接：一个请求占了两个就会卡住，测试里马上能发现
        self.eng = create_engine(PG or f"sqlite:///{folder}/t.db", poolclass=QueuePool, pool_size=1, max_overflow=0, pool_timeout=3)
        self.stored, self.told, self.log = dict(EASY), [], []
        if PG:
            with self.eng.begin() as c:
                c.execute(text("DROP SCHEMA public CASCADE"))
                c.execute(text("CREATE SCHEMA public"))

    def engine(self):
        return self.eng

    def session(self):
        return Session(self.eng)

    def db(self):
        def get():
            with self.session() as db:
                yield db

        return Depends(get)

    def user(self, *perms):
        def who(x_can: str | None = Header(None)):
            if x_can is None:
                raise HTTPException(401)
            if set(perms) - set(x_can.split()):
                raise HTTPException(403)
            return Me(x_can.split())

        return Depends(who)

    def can(self, user, perm):
        return perm in user.perms

    def setting(self, key, default=None):
        return self.stored.get(key, default)

    def who_can(self, db, perm):
        return [1]

    def client_ip(self, request):
        return request.headers.get("x-ip", "")

    def notify(self, db, user_ids, kind, title, body="", link=""):
        self.told.append((title, body, link))

    def audit(self, db, user, action, target="", detail="", request=None):
        self.log.append((user and user.id, action, detail))


class Bench:
    """一个访客、一个站长，外加常用的几个动作。"""

    def __init__(self, site, more=()):
        self.host, self.safe = site, Safe()
        self.kit = Kit(site, [self.safe, *more, Comments()], replace=OURS)
        self.kit.prepare()
        self.kit.start()
        app = FastAPI()
        app.include_router(self.kit.router())
        self.site = TestClient(app, headers={"origin": SITE})
        self.admin = TestClient(app, headers={"x-can": "comments:manage"})
        self.make = sessionmaker(site.eng)

    def say(self, text="你好", ip="1.2.3.4", path="/posts/a/", token=None, **more):
        token = token or self.site.get("/v1/comments", params={"path": path}).json()["token"]
        return self.site.post("/v1/comments", headers={"x-ip": ip}, json={"path": path, "nick": "路人", "text": text, "token": token, **more})

    def read(self, path="/posts/a/", **more):
        return self.site.get("/v1/comments", params={"path": path, **more}).json()

    def set(self, cid, state):
        return self.admin.post(f"/admin/comments/{cid}/state", json={"state": state})


@pytest.fixture
def site(tmp_path):
    it = Site(tmp_path)
    yield it
    it.eng.dispose()


@pytest.fixture
def bench(site):
    it = Bench(site)
    yield it
    it.kit.stop()


@pytest.fixture
def kit(bench):
    return bench.kit
