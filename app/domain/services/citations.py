"""Reading the [n] passage citations in an assistant answer."""
import re
from typing import List

# [2], [1, 3], [1,2,4]
_CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def cited_numbers(answer: str, valid: int) -> List[int]:
    """Passage numbers cited in the answer, in order of first citation.

    Numbers outside 1..valid (a passage the search never returned) are
    ignored.
    """
    seen: List[int] = []
    for match in _CITATION.finditer(answer):
        for part in match.group(1).split(","):
            n = int(part)
            if 1 <= n <= valid and n not in seen:
                seen.append(n)
    return seen


def strip_citations(text: str) -> str:
    """The text without [n] markers.

    Earlier answers sent back as chat history lose their markers: the
    numbers belonged to that answer's searches and would be misread as
    passages of the new one.
    """
    return re.sub(r"\s*" + _CITATION.pattern, "", text)
