"""导入 Twikoo 导出的评论。按旧编号去重，重复执行不会多出来，也不会改动已经导过的。

不导入 IP、浏览器标识和邮箱 MD5。评论原文是 HTML，先还原成文字，再按这边的规则重新生成。
"""
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from .ids import new_id
from .service import clean_path, kept
from .store import Comment
from .text import clean_link, render
from .words import T


class _Words(HTMLParser):
    """HTML 变回文字，只留这边认得的几样：粗体、代码、链接、引用、换行。"""
    BLOCKS = {"p", "div", "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__()
        self.out, self.links, self.quoted, self.pre, self.muted = [""], [], 0, 0, 0

    def add(self, text: str) -> None:
        self.out[-1] += text

    def line(self, gap: bool = False) -> None:
        if self.out[-1]:
            self.out.append("")
        if gap and len(self.out) > 1 and self.out[-2]:
            self.out.append("")
        if self.quoted and not self.out[-1]:
            self.out[-1] = "> "

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style"):
            self.muted += 1
        elif tag == "blockquote":
            self.quoted += 1
            self.line(gap=True)
        elif tag == "pre":
            self.line(gap=True)
            self.pre += 1
        elif tag == "br" or tag in ("li", "tr"):
            self.out.append("> " if self.quoted else "")
            if tag == "li":
                self.add("· ")
        elif tag in self.BLOCKS:
            self.line(gap=not self.quoted)
        elif tag in ("strong", "b"):
            self.add("**")
        elif tag == "code" and not self.pre:
            self.add("`")
        elif tag == "a":
            self.links.append((clean_link(attrs.get("href") or ""), len(self.out), len(self.out[-1])))
        elif tag == "img":
            src = clean_link(attrs.get("src") or "")  # 表情留它的名字，别的图片留地址
            self.add(attrs.get("alt") or "[表情]" if "emotion" in (attrs.get("class") or "") else f" {src} " if src else "")  # i18n: 命令行

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.muted = max(self.muted - 1, 0)
        elif tag == "blockquote":
            self.quoted = max(self.quoted - 1, 0)
            self.line(gap=True)
        elif tag == "pre":
            self.pre = max(self.pre - 1, 0)
            self.line(gap=True)
        elif tag in self.BLOCKS:
            self.line(gap=not self.quoted)
        elif tag in ("strong", "b"):
            self.add("**")
        elif tag == "code" and not self.pre:
            self.add("`")
        elif tag == "a" and self.links:
            href, row, col = self.links.pop()
            said = self.out[-1][col:] if len(self.out) == row else ""
            if href and href.rstrip("/") != said.strip().rstrip("/"):
                self.add(f" {href} ")

    def handle_data(self, data):
        if self.muted:
            return
        if self.pre:
            for i, line in enumerate(data.strip("\n").split("\n")):
                if i:
                    self.out.append("")
                self.add(f"`{line.replace('`', chr(39))}`" if line.strip() else "")
        else:
            self.add(re.sub(r"\s+", " ", data))


def words(html: str) -> str:
    parser = _Words()
    parser.feed(html)
    parser.close()
    lines = [re.sub(r"  +", " ", line).strip() for line in parser.out]
    text = "\n".join("" if line in (">", "****", "``") else line for line in lines).replace("\0", "")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def load(raw: str) -> list[dict]:
    """管理面板导出的是一个数组；有的是一行一条，或包在 data、results 里。"""
    try:
        got = json.loads(raw)
    except json.JSONDecodeError:
        got = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if isinstance(got, dict):
        got = got.get("data") or got.get("results") or [got]
    if not isinstance(got, list) or not all(isinstance(c, dict) and "_id" in c and "comment" in c for c in got):
        raise ValueError("这不像 Twikoo 导出的评论文件")  # i18n: 命令行
    return got


@dataclass
class Report:
    total: int = 0
    known: int = 0
    states: Counter = field(default_factory=Counter)
    paths: Counter = field(default_factory=Counter)
    owners: int = 0
    pinned: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def new(self) -> int:
        return sum(self.states.values())

    def lines(self) -> list[str]:
        """给人看的清单，不带邮箱和 IP。"""
        out = [f"共 {self.total} 条：新的 {self.new} 条，以前导过的 {self.known} 条",  # i18n: 命令行
               f"公开 {self.states['public']} 条，垃圾 {self.states['spam']} 条，其中站长写的 {self.owners} 条"]  # i18n: 命令行
        if self.pinned:
            out.append(f"有 {self.pinned} 条置顶的，照样置顶")  # i18n: 命令行
        out += ["", "对应的文章："] + [f"  {n:>4}  {path}" for path, n in self.paths.most_common()]  # i18n: 命令行
        return out + (["", f"要留意的 {len(self.problems)} 处："] + [f"  {p}" for p in self.problems] if self.problems else [])  # i18n: 命令行


def _id(value) -> str:
    value = value.get("$oid") if isinstance(value, dict) else value
    return str(value or "")[:64]


def _time(value) -> int | None:
    value = value.get("$numberLong") or value.get("$date") if isinstance(value, dict) else value
    try:
        at = int(value)
    except (TypeError, ValueError):
        return None
    return at if 0 < at < 10**14 else None


def _path(url: str, moved: dict[str, str]) -> str | None:
    try:
        path = clean_path(unquote(urlsplit(str(url or "")).path))
    except ValueError:
        return None
    return moved.get(path, path) if path else None


def bring(db: Session, vault, rows: list[dict], *, moved: dict[str, str] | None = None, owner_mail: str = "") -> Report:
    """放进数据库但不提交，由调用方决定留下还是丢掉，所以试导和正式导走的是同一段代码。"""
    moved = {clean_path(a): clean_path(b) for a, b in (moved or {}).items()}
    if None in moved or None in moved.values():
        raise ValueError("地址替换规则格式错误，应为 /旧地址/=/新地址/")  # i18n: 命令行
    report, done = Report(total=len(rows)), {c.legacy_id: c for c in db.scalars(select(Comment).where(Comment.legacy_id.is_not(None)))}
    report.known = len({_id(r["_id"]) for r in rows} & set(done))
    waiting = sorted((r for r in rows if _id(r["_id"]) not in done), key=lambda r: _time(r.get("created")) or 0)

    def put(r: dict) -> None:
        old = _id(r["_id"])
        name = f"{old[:8]}（{str(r.get('nick') or '')[:12]}）"
        if not old or old in done:
            return report.problems.append(f"{name} 编号重复或没有编号，跳过")  # i18n: 命令行
        path, at, text = _path(r.get("url"), moved), _time(r.get("created")), words(str(r.get("comment") or ""))
        if not path or not at or not text:
            return report.problems.append(f"{name} {'地址认不出来' if not path else '没有时间' if not at else '内容是空的'}，跳过")  # i18n: 命令行
        # 楼主先导，这里找不到就是旧数据里没有
        root, parent = done.get(_id(r.get("rid"))), done.get(_id(r.get("pid")))
        if _id(r.get("rid")) and not root:
            report.problems.append(f"{name} 找不到它回复的那一楼，单独放成一楼")  # i18n: 命令行
        if root and root.path != path:
            report.problems.append(f"{name} 和楼主不在同一篇文章，单独放成一楼")  # i18n: 命令行
            root = None
        mail, owner = str(r.get("mail") or "").strip().lower(), bool(r.get("master"))
        if owner and owner_mail and mail != owner_mail.strip().lower():
            report.problems.append(f"{name} 标着站长，邮箱却不是你的，当成访客")  # i18n: 命令行
            owner = False
        nick, state = str(r.get("nick") or "匿名").strip()[:40] or "匿名", "spam" if r.get("isSpam") else "public"  # i18n: 命令行
        mail = "" if owner or not re.fullmatch(r"[^@\s]{1,100}@[^@\s]{1,95}\.[^@\s]+", mail) else mail
        row = Comment(
            id=new_id(), legacy_id=old, path=path, root_id=root and (root.root_id or root.id), parent_id=root and (parent if parent and parent.path == path else root).id,
            nick=nick, mail=vault.seal("comments.mail", mail), mail_tag=vault.tag("mail", mail) if mail else "",
            avatar="owner" if owner else vault.tag("face", f"{nick}|{mail}")[:16], link="" if owner else clean_link(str(r.get("link") or "")),
            text=text, html=render(text), state=state, owner=owner, **kept([T("why.twikoo")] if state == "spam" else []),
            created=at, updated=_time(r.get("updated")) or at, told=True, pinned=bool(r.get("top")) and not root and state == "public")
        db.add(row)
        db.flush()
        done[old] = row
        report.states[state] += 1
        report.paths[path] += 1
        report.owners += owner
        report.pinned += row.pinned

    # 先导楼主，再导回复；回复按时间排，回复的回复自然在后面
    for r in waiting:
        if not _id(r.get("rid")):
            put(r)
    for r in waiting:
        if _id(r.get("rid")):
            put(r)
    return report
