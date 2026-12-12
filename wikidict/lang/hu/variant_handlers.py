import re

RE_HTML_TAG = re.compile(r"<[^>]*>")


def render_rev_flexion(tpl: str, parts: list[str], data: object, word: str) -> str:
    """A form taken from an inflection table: without HTML tags, and with at least one letter (empty cells have `-`)."""
    form = RE_HTML_TAG.sub("", parts[0]).strip()
    return form if any(char.isalpha() for char in form) else ""


def lemma_at(index: int):  # type: ignore[no-untyped-def]
    """The lemma of a form-of template, given as its *index*-th positional argument (links are unwrapped)."""

    def render(tpl: str, parts: list[str], data: object, word: str) -> str:
        return parts[index].strip(" []") if len(parts) > index else ""

    return render


handlers = {
    "flexion": lambda tpl, parts, data, word: parts[0],
    "rev-flexion": render_rev_flexion,
    # Form-of templates
    "accusative of": lemma_at(1),  # {{accusative of|hu|rövidebb}}
    "felsőfok": lemma_at(1),  # {{felsőfok|hu|inaktív}}
    "form of": lemma_at(2),  # {{form of|hu|főnévi igenévi alakja|bízik|invert=1}}
    "hunmultE3": lemma_at(0),  # {{hunmultE3|[[esik]]}}
    "inflection of": lemma_at(1),  # {{inflection of|hu|eltéved||past}}
    "középfok": lemma_at(0),  # {{középfok|[[jó]]}}
    "nonstandard spelling of": lemma_at(1),  # {{nonstandard spelling of|cmn|sc=Latn|mī}
    "plural of": lemma_at(1),  # {{plural of|hu|szék}}
    "többesszám": lemma_at(0),  # {{többesszám|[[briliáns]]}}
}
