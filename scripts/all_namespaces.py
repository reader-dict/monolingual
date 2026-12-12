from scripts_utils import get_content

url = "https://{0}.wiktionary.org/w/api.php?action=query&meta=siteinfo&siprop={1}&format=json"

# https://en.wiktionary.org/wiki/Wiktionary:Namespace
ids = {6, 14}  # File, and Category

results: dict[str, list[str]] = {}
# XXX_LOCALES
locales = (
    "bg",
    "ca",
    "cs",
    "da",
    "de",
    "el",
    "en",
    "eo",
    "es",
    "eu",
    "fi",
    "fr",
    "hu",
    "it",
    "ja",
    "jbo",
    "ko",
    "la",
    "lt",
    "mg",
    "nl",
    "no",
    "pl",
    "pt",
    "ro",
    "ru",
    "sv",
    "th",
    "tr",
    "uk",
    "zh",
)

for locale in locales:
    result_discard_last: list[str] = []
    for kind in ("namespaces", "namespacealiases"):
        json = get_content(url.format(locale, kind), as_json=True)
        data = json["query"][kind]
        if kind == "namespaces":
            result_discard_last.extend(data[str(id_)]["*"] for id_ in ids)
        else:
            result_discard_last.extend(namespace["*"] for namespace in data if namespace["id"] in ids)
    results[locale] = sorted(result_discard_last)

print("namespaces =", end=" ")
print(results)
