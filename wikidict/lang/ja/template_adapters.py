# Category links are dropped from the output, but computing them is costly: `context/show` calls the 113 KB
# `context/data` up to 5 times per label (once for the label, up to 4 times for its categories), and `タグ`
# invokes `モジュール:ja` for a sort key used only in categories. Keep only what is displayed.
CONTEXT_SHOW_CATEGORIES = "{{#switch:{{NAMESPACE}}||付録="


def context_show(body: str) -> str:
    """Drop the trailing category block, keeping the label and its separator.

    >>> context_show("{{#if:{{{1|}}}|{{label}}{{#switch:{{NAMESPACE}}||付録=[[カテゴリ:foo]]}}}}")
    '{{#if:{{{1|}}}|{{label}}}}'
    >>> context_show("unchanged")
    'unchanged'
    """
    if (start := body.find(CONTEXT_SHOW_CATEGORIES)) == -1:
        return body
    # The block is the last thing of the outer `{{#if:{{{1|}}}|…}}`
    return body[:start] + "}}"


adapters = {
    "テンプレート:context/show": context_show,
    "テンプレート:タグ": lambda _: (
        "{{#if:{{{label|}}}|{{#ifeq:{{{label|}}}|no||{{qualifier|{{{label}}}}}}}"
        "|{{context|lang={{#ifeq:{{{1}}}||-|{{{1}}}}}|{{{2}}}|{{{3|}}}|{{{4|}}}|{{{5|}}}|{{{6|}}}|{{{7|}}}|{{{8|}}}|{{{9|}}}}}}}"
    ),
    "テンプレート:wikipedia-s": lambda _: (
        "[[{{{1}}}{{#if: {{{label|}}} | {{!}}{{{label}}} | {{#if: {{{2|}}} | {{!}}{{{2|}}} }} }}]]"
    ),
}
