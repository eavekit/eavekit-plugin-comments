"""要存的文字可能是别的插件给的：它们各有一份同样写法的 Words，不是同一个类。"""
from eavekit import i18n

from eavekit_comments import service
from eavekit_comments.store import Comment


class Words(i18n.Text):
    def to(self, lang):
        return self.words.get(lang, str(self))


def test_words_of_another_plugin():
    theirs = Words("存好了")
    theirs.words = {"en": "Saved"}
    (got,) = service.reasons(Comment(**service.kept([theirs])))
    assert got == "存好了" and got.to("en") == "Saved"
