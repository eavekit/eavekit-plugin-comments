"""评论文字变成 HTML：先全部转义，再只认粗体、代码、链接、引用。"""
import re
from html import escape
from urllib.parse import urlsplit

_URL = re.compile(r"https?://[^\s<>\"'，。；！？、（）《》]+")
_BOLD = re.compile(r"\*\*(\S(?:[^*\n]*\S)?)\*\*")


def clean_link(url: str) -> str:
    url = url.strip()
    if not url or len(url) > 300 or re.search(r"[\s\x00-\x1f]", url):
        return ""
    try:
        parts = urlsplit(url)
        return url if parts.scheme in ("http", "https") and parts.hostname and "@" not in parts.netloc else ""
    except ValueError:
        return ""


def _words(text: str) -> str:
    out, at = [], 0
    for hit in _URL.finditer(text):
        url = hit.group().rstrip(".,;:!?)*")
        if not clean_link(url):
            continue
        out.append(_BOLD.sub(r"<strong>\1</strong>", escape(text[at:hit.start()])))
        out.append(f'<a href="{escape(url)}" rel="nofollow noopener ugc" target="_blank">{escape(url)}</a>')
        at = hit.start() + len(url)
    return "".join(out) + _BOLD.sub(r"<strong>\1</strong>", escape(text[at:]))


def _line(text: str) -> str:
    return "".join(f"<code>{escape(p[1:-1])}</code>" if i % 2 else _words(p) for i, p in enumerate(re.split(r"(`[^`\n]+`)", text)))


def render(text: str) -> str:
    blocks = []
    for part in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        for quoted, lines in _runs(part.split("\n")):
            body = "<br>".join(_line(line) for line in lines)
            blocks.append(f"<blockquote><p>{body}</p></blockquote>" if quoted else f"<p>{body}</p>")
    return "".join(blocks)


def _runs(lines: list[str]):
    runs: list[tuple[bool, list[str]]] = []
    for line in lines:
        quoted = line.startswith(">")
        if not runs or runs[-1][0] != quoted:
            runs.append((quoted, []))
        runs[-1][1].append(line[1:].strip() if quoted else line)
    return runs


def link_count(text: str) -> int:
    return len(re.findall(r"https?://|www\.", text, re.I))
