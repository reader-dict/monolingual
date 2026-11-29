from optparse import Values

from scour.scour import scourString

SCOUR_OPTIONS = Values(
    defaults={
        "enable_viewboxing": True,
        "group_create": True,
        "newlines": False,
        "quiet": True,
        "remove_descriptions": True,
        "remove_descriptive_elements": True,
        "remove_metadata": True,
        # "shorten_ids": True,  # /!\ When set to True, display will be incorrect
        "strip_comments": True,
        "strip_xml_prolog": True,
    }
)


def optimize(svg_raw: str) -> str:
    """Optimize a given SVG."""
    # Without the final newline of scour, that would show as a space before the punctuation after a formula
    return str(scourString(svg_raw, options=SCOUR_OPTIONS)).rstrip()
