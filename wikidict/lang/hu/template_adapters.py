_suffixes = [
    "fej",  # headword code
    "Horizontal TOC",
    "redlink category",
    "rfdef",  # reference needed, it includes FULLPAGENAME
    "wikipedia",
    "wp",
]

adapters = {
    "Sablon:címszó-nyelvkód": lambda _: "=={{{1}}}==",
    "Sablon:CMN": lambda _: "==cmn==",
    "Sablon:cmn-pinyin": lambda _: "==cmn==\n===Pinjin átírás===",
    "Sablon:fordítás-nyelvkód": lambda _: "{{{1}}}",
    "Sablon:hebgyök": lambda _: "==he==",
    "Sablon:hunmell2": lambda _: "===Melléknév===",
    **dict.fromkeys({f"Sablon:{suffix}" for suffix in _suffixes}, lambda _: ""),
}
