from pointread.capture import Target
from pointread.ocr import OcrWord, layout, merge_line_rects


def line(y, *words, x0=10, h=20):
    out, x = [], x0
    for w in words:
        out.append((w, (x, y, x + 10 * len(w), y + h)))
        x += 10 * len(w) + 8
    return out


LINES = [
    line(0, "Title"),
    line(40, "The", "marmalade", "lighthouse"),
    line(64, "stood", "by", "the", "sea."),
    line(110, "Next", "paragraph", "here."),
]


def test_layout_groups_paragraphs_and_offsets():
    page = layout(LINES, (100, 200), "en")
    assert page.text == "Title\nThe marmalade lighthouse stood by the sea.\nNext paragraph here."
    for w in page.words:  # every word box points at its own text
        assert page.text[w.start:w.end] in {x for ln in LINES for x, _ in ln}
    assert [page.text[a:b] for a, b, _ in page.paragraphs] == [
        "Title", "The marmalade lighthouse stood by the sea.", "Next paragraph here."]


def test_layout_moves_boxes_to_screen_coordinates():
    page = layout(LINES, (100, 200), "en")
    first = page.words[0]
    assert first.rect == (110, 200, 160, 220)


def test_merge_line_rects():
    assert merge_line_rects([(0, 0, 10, 20), (14, 1, 30, 21), (0, 40, 10, 60)]) == [(0, 0, 30, 21), (0, 40, 10, 60)]


def test_target_rects_in_ocr_mode():
    page = layout(LINES, (0, 0), "en")
    t = Target(text=page.text, block_rect=(0, 0, 1000, 1000), ocr_words=page.words)
    i = page.text.find("marmalade lighthouse stood")
    rects = t.rects(i, i + len("marmalade lighthouse stood"))
    assert len(rects) == 2  # one box per line
    assert t.rects(i, i + 9) == [next(w.rect for w in page.words if page.text[w.start:w.end] == "marmalade")]


def test_target_rects_clipped_to_region():
    t = Target(text="ab", block_rect=(0, 0, 50, 50), ocr_words=[OcrWord(0, 2, (40, 40, 80, 60))])
    assert t.rects(0, 2) == [(40, 40, 50, 50)]


def test_merge_line_rects_with_uneven_tops():
    # real PDF case: word tops differ by a pixel, and sorting by top interleaved them
    words = [(689, 537, 760, 559), (766, 538, 816, 559), (821, 538, 900, 555), (883, 537, 931, 555),
             (936, 538, 1254, 555)]
    assert merge_line_rects(words) == [(689, 537, 1254, 559)]


def test_merge_line_rects_keeps_columns_apart():
    assert merge_line_rects([(0, 0, 100, 20), (400, 0, 500, 20)]) == [(0, 0, 100, 20), (400, 0, 500, 20)]


def test_ocr_starts_at_sentence_under_pointer():
    from pointread.capture import ocr_sentence_start
    page = layout(LINES, (0, 0), "en")
    # pointer on "stood" (second line of the paragraph) -> its sentence starts at "The marmalade"
    stood = next(w for w in page.words if page.text[w.start:w.end] == "stood")
    x, y = (stood.rect[0] + stood.rect[2]) // 2, (stood.rect[1] + stood.rect[3]) // 2
    assert page.text[ocr_sentence_start(page, x, y):].startswith("The marmalade")
    nxt = next(w for w in page.words if page.text[w.start:w.end] == "paragraph")
    assert page.text[ocr_sentence_start(page, nxt.rect[0] + 2, nxt.rect[1] + 2):].startswith("Next paragraph")
