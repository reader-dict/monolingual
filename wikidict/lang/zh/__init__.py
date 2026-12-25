"""Chinese language."""

import re
from collections.abc import Callable
from functools import lru_cache

import regex

from .template_overrides import overrides as template_overrides  # noqa: F401

LANG = __name__.rsplit(".", 1)[-1]

random_word_url = "https://zh.wiktionary.org/wiki/Special:RandomRootpage"

section_patterns = ("#", ":")
head_sections = (
    "漢語",  # Chinese trad
    "汉语",  # Chinese simp
    "跨語言",  # Translingual
)
etyl_section = ("词源", "詞源", *[f"词源 {idx}" for idx in range(1, 20)])
section_sublevels = (3, 4)
sections = (
    *etyl_section,
    # https://zh.wiktionary.org/w/index.php?title=Module:Headword/data&oldid=9239080#L-41
    # abbreviation
    "縮寫",
    "缩写",
    # acronym
    "首字母縮略詞",
    "首字母缩略词",
    # adjective
    "形容詞",
    "形容词",
    # adverb
    "副詞",
    "副词",
    # affix
    "綴詞",
    "缀词",
    # article
    "冠詞",
    "冠词",
    # Chinese character
    # "漢字",  # See #2634
    # "汉字",  # See #2634
    # conjunction
    "連詞",
    "连词",
    # definitions
    "释义",
    # determiners
    "限定詞",
    "限定词",
    # diacritical marks
    "附加符號",
    "附加符号",
    # idiom
    "熟語",
    "熟语",
    "俗語",
    "俗语",
    # infixe
    "中綴",
    "中缀",
    # interfixe
    "間綴",
    "间缀",
    # interjection
    "感嘆詞",
    "感叹词",
    "感歎詞",
    # letter
    # "字母",  # See #2634
    # morpheme
    "詞素",
    "词素",
    # noun
    "名詞",
    "名词",
    # number
    "數字",
    "数字",
    # numeral symbol
    "數字符號",
    "数字符号",
    # numeral
    "數詞",
    "数词",
    # particle
    "助詞",
    "助词",
    # phrase
    "短語",
    "短语",
    # prefixe
    "前綴",
    "前缀",
    # preposition
    "介詞",
    "介词",
    # pronoun
    "代詞",
    "代词",
    # proper noun
    "專有名詞",
    "专有名词",
    # proverb
    "諺語",
    "谚语",
    # punctuation mark
    "標點符號",
    "标点符号",
    # suffixe
    "後綴",
    "后缀",
    # syllable
    "音節",
    "音节",
    # symbol
    "符號",
    "符号",
    # synonyms
    "同義詞",
    "同义词",
    # verb
    "動詞",
    "动词",
    # others
    "羅馬化",  # romanization
    "含义",  # meaning
    "開光",  # enlightenment
    "分詞",  # participle
    "分词",  # part of speech
    "釋義",  # explanation
)

templates_ignored = (
    "{{attention",
    "{{attn",
    "{{audio",
    "{{cite-",
    "{{dead link",
    "{{Dead link",
    "{{def-",
    "{{rf",
    "{{Rf",
)

RE_FIND_PRONS = re.compile(r"\[\[[^#]++#官話\|([^\]]++)\]\]")


@lru_cache
def cache_pattern(locale: str) -> re.Pattern[str]:
    return re.compile(rf"(\{{\{{{locale}-pron[^}}]++}}}})")


def find_pronunciations(code: str, locale: str) -> list[str]:
    """
    >>> from wikidict import context
    >>> _ = context.reset(LANG)
    >>> context.new_word("word")

    >>> find_pronunciations("{{zh-pron|m=bǎi jiàzi|c=baai2 gaa3 zi2|j=bai2 jia3 zeh|cat=v}}", LANG)
    ['/bǎi jiàzi/']
    >>> find_pronunciations("{{zh-pron|m=shāohòu|c=saau2 hau6|cat=adv,v}}", LANG)
    ['/shāohòu/']
    """
    from wikidict import context

    res: set[str] = set()
    for tpl in cache_pattern(locale).findall(code):
        if pron := RE_FIND_PRONS.search(context.expand(tpl, LANG)):
            res.add(pron[1])
    return sorted(f"/{pron}/" for pron in res)


RE_CLEANUPS: list[tuple[re.Pattern[str] | regex._main.Pattern[str], str | Callable[[re.Match[str]], str]]] = [
    # `{{zh-pron...` → `# {{zh-pron...`
    (re.compile(r"(?m)^\{\{zh-pron"), "# {{zh-pron"),
    # `# {{zh-pron\n|...` → `# {{zh-pron|...`
    (re.compile(r"(?m)^# \{\{zh-pron[^\}]*+\}\}"), lambda m: m[0].replace("\n", "")),
    # `; '''限定代詞'''` → `:: 限定代詞`
    # `;限定代詞` → `:: 限定代詞`
    # (skipped due to #2655)
    # (re.compile(r"(?m)^[;:][ ]*'*[^' {]+'*"), ""),
    # Example: 興{xīng}
    (regex.compile(r"(?<=\[?\p{Han}\]?)(\{[^{}]++\})"), ""),
    # Example: -{适}-
    (regex.compile(r"-\{\p{Han}\}-"), ""),
]


def adjust_wikicode(
    code: str,
    locale: str,
    *,
    templates_status: list[tuple[str, str]] | None = None,
    word: str = "",
) -> str:
    r"""
    >>> adjust_wikicode("==漢語==\n{{zh-pron\n|m=huángmǎguà,er=y\n|c=wong4 maa5 kwaa3-2\n|cat=n\n}}", LANG)
    '==漢語==\n# {{zh-pron|m=huángmǎguà,er=y|c=wong4 maa5 kwaa3-2|cat=n}}'

    >>> adjust_wikicode("興{xīng}", LANG)
    '興'
    >>> adjust_wikicode("[群]{Qún}", LANG)
    '[群]'
    >>> adjust_wikicode("月亮是眾生不停輪迴轉世的象徵{{...}}所以用“月亮”這", LANG)
    '月亮是眾生不停輪迴轉世的象徵{{...}}所以用“月亮”這'

    >>> adjust_wikicode("-{适}-", LANG)
    ''

    >> adjust_wikicode("==漢語==\n; '''限定代詞'''", LANG)
    '==漢語==\n'
    >> adjust_wikicode("==漢語==\n;限定代詞", LANG)
    '==漢語==\n'
    >> adjust_wikicode("==漢語==\n:限定代詞", LANG)
    '==漢語==\n'
    >> adjust_wikicode("==漢語==\n; “位置，立場”\n: 來自《{{w|史記}}》：\n:{{zh-x|敢 犯 顏色 以 達 主義，不-顧 其 身。為 國家 樹 長-畫。|[一個人]敢於触犯[君主]威嚴的面孔，這樣才能讓[君主]理解[自己]的'''立場'''；一個人不在乎自己的生命，而是為國家做長遠打算。|ref=Shiji|collapsed=yes}}\n; “意識形態”\n:{{wasei kango|主%義|しゅ%ぎ}}。", LANG)
    "==漢語==\n 來自《{{w|史記}}》：\n:{{zh-x|敢 犯 顏色 以 達 主義，不-顧 其 身。為 國家 樹 長-畫。|[一個人]敢於触犯[君主]威嚴的面孔，這樣才能讓[君主]理解[自己]的'''立場'''；一個人不在乎自己的生命，而是為國家做長遠打算。|ref=Shiji|collapsed=yes}}\n{{wasei kango|主%義|しゅ%ぎ}}。"
    """
    for pattern, rpl in RE_CLEANUPS:
        code = pattern.sub(rpl, code)
    return code
