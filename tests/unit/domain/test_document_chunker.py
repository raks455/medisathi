import pytest

from app.domain.services.citations import cited_numbers, strip_citations
from app.domain.services.document_chunker import (
    DocumentFormatError, chunk_markdown, parse_document,
)

HEADER = "---\ntitle: Test medicine\npublisher: Test publisher\nsource: https://example.org/x\n---\n"


def test_parse_document_reads_header_and_body():
    fields, body = parse_document("\ufeff" + HEADER.replace("\n", "\r\n") + "## Uses\r\nText")
    assert fields == {"title": "Test medicine", "publisher": "Test publisher",
                      "source": "https://example.org/x"}
    assert body == "## Uses\nText"


@pytest.mark.parametrize("text", [
    "## No header\ntext",
    "---\ntitle: x\npublisher: y\n## never closed",
    "---\ntitle: x\npublisher: y\n---\nbody",          # no source
])
def test_parse_document_refuses_documents_without_full_header(text):
    with pytest.raises(DocumentFormatError):
        parse_document(text)


def test_chunks_follow_headings_with_parent_path():
    body = "Intro line.\n\n## Side effects\nCommon.\n\n### Serious\nRare.\n\n## Pregnancy\nAsk."
    chunks = chunk_markdown(body)
    assert [(c.section, c.content) for c in chunks] == [
        (None, "Intro line."),
        ("Side effects", "Common."),
        ("Side effects > Serious", "Rare."),
        ("Pregnancy", "Ask."),
    ]


def test_long_section_is_split_with_overlap_and_size_limit():
    paragraphs = [f"Paragraph {i} " + "word " * 40 for i in range(10)]
    chunks = chunk_markdown("## Long\n" + "\n\n".join(paragraphs), max_chars=500, overlap=80)
    assert len(chunks) > 1
    assert all(len(c.content) <= 500 for c in chunks)
    assert all(c.section == "Long" for c in chunks)
    # Every paragraph is somewhere, and the next chunk starts with the end of the previous.
    joined = " ".join(c.content for c in chunks)
    assert all(f"Paragraph {i}" in joined for i in range(10))
    assert chunks[1].content.split("\n\n")[0] in chunks[0].content


def test_single_huge_paragraph_is_cut_at_sentences():
    text = " ".join(f"Sentence number {i} is here." for i in range(100))
    chunks = chunk_markdown(text, max_chars=300, overlap=50)
    assert all(len(c.content) <= 300 for c in chunks)
    assert "Sentence number 99 is here." in chunks[-1].content


def test_cited_numbers_in_first_citation_order_and_only_valid():
    answer = "Take with food [2]. It may cause headache [1, 3][2]. Not [9] or [0]."
    assert cited_numbers(answer, valid=3) == [2, 1, 3]


def test_strip_citations():
    assert strip_citations("Take with food [2]. Headache [1, 3].") == "Take with food. Headache."
