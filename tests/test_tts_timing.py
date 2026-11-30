import numpy as np

from pointread.capture import clip_rects
from pointread.tts import align_words, estimate_words


def _audio(lead=0.2, speech=2.0, tail=0.3, sr=24_000):
    a = np.zeros(int(sr * (lead + speech + tail)), np.float32)
    a[int(sr * lead):int(sr * (lead + speech))] = 0.5
    return a


def test_estimate_words_cover_speech_in_order():
    words = estimate_words("Le lendemain, elle est partie.", _audio())
    assert [w.text for w in words] == ["Le", "lendemain", "elle", "est", "partie"]
    assert abs(words[0].start - 0.2) < 0.01
    assert words[-1].end <= 2.2 + 0.01
    assert all(a.start < b.start for a, b in zip(words, words[1:]))
    # longer words get more time
    assert (words[1].end - words[1].start) > (words[0].end - words[0].start)


def test_estimated_words_align_to_raw_text():
    raw = "Le lendemain, elle est partie très tôt."
    spans = align_words(raw, estimate_words(raw, _audio()))
    assert [raw[a:b] for a, b, *_ in spans] == ["Le", "lendemain", "elle", "est", "partie", "très", "tôt"]


def test_estimate_words_silence_and_empty():
    assert estimate_words("", _audio()) == []
    assert len(estimate_words("Bonjour.", np.zeros(2400, np.float32))) == 1


def test_clip_rects():
    box = (0, 100, 500, 400)
    assert clip_rects([(10, 50, 60, 70)], box) == []                 # scrolled above
    assert clip_rects([(10, 90, 60, 120)], box) == [(10, 100, 60, 120)]  # half visible
    assert clip_rects([(10, 200, 60, 220)], box) == [(10, 200, 60, 220)]
    assert clip_rects([(10, 200, 60, 220)], None) == [(10, 200, 60, 220)]
    assert clip_rects([(10, 200, 60, 220)], (0, 0, 0, 0)) == []      # minimized owner
