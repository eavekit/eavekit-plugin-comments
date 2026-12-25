import re

import pytest

from eavekit_comments.service import clean_path
from eavekit_comments.text import clean_link, render


def test_marks():
    assert render("**重点** `a<b`\n> 引用\n后面") == "<p><strong>重点</strong> <code>a&lt;b</code></p><blockquote><p>引用</p></blockquote><p>后面</p>"
    assert render("看 https://a.com/x?a=1&b=2。") == '<p>看 <a href="https://a.com/x?a=1&amp;b=2" rel="nofollow noopener ugc" target="_blank">https://a.com/x?a=1&amp;b=2</a>。</p>'


@pytest.mark.parametrize("bad", [
    "<script>alert(1)</script>", '<img src=x onerror="alert(1)">', "[x](javascript:alert(1))", 'https://a.com/"onmouseover="alert(1)', "https://a.com/'><svg/onload=alert(1)>",
    "`<b>`**<i>**", "**https://a.com/**<x>", "> <iframe src=//evil>", "`https://a.com` <a href=x>",
])
def test_no_markup_survives(bad):
    html = render(bad)
    assert set(re.findall(r"</?(\w+)", html)) <= {"p", "br", "strong", "code", "a", "blockquote"}
    for tag in re.findall(r"<a [^>]*>", html):
        assert re.fullmatch(r'<a href="https?://[^"<>]*" rel="nofollow noopener ugc" target="_blank">', tag)


def test_links():
    assert clean_link("https://a.com/x") == "https://a.com/x"
    for bad in ["javascript:alert(1)", "data:text/html,x", "//a.com", "https://", "https://u:p@a.com", "https://a.com/\nx", "http://[::1"]:
        assert clean_link(bad) == ""


def test_paths():
    assert clean_path("/posts/a") == clean_path("/posts/a/") == clean_path("/posts/a/index.html") == clean_path("/posts/a/?x=1#b") == "/posts/a/"
    assert clean_path("/") == "/"
    for bad in ["posts/a", "//evil.com/", "https://a.com/", "/a b/", "/" + "a" * 400]:
        assert clean_path(bad) is None
