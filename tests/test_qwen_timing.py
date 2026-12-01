"""Estimated word timings (engines without timestamps) and playback gap counting."""
import collections
import threading

import numpy as np

from pointread.tts import estimated_spans, spans_in_chunk


def test_estimated_spans_follow_the_rate():
    text = "The keeper counted ships."
    spans = estimated_spans(text, rate_cps=10, lead_s=0.1)
    assert [text[a:b] for a, b, *_ in spans] == ["The", "keeper", "counted", "ships"]
    assert spans[0][2] == 0.1 and abs(spans[1][2] - (0.1 + 4 / 10)) < 1e-9   # "keeper" starts at char 4
    assert all(s[2] < s[3] for s in spans) and all(x[2] < y[2] for x, y in zip(spans, spans[1:]))
    slow = estimated_spans(text, rate_cps=5, lead_s=0.1)
    assert slow[-1][2] > spans[-1][2]                     # slower voice -> later words


def test_spans_are_split_across_chunks_with_chunk_relative_times():
    spans = [(0, 3, 0.1, 0.4), (4, 10, 0.5, 1.1), (11, 18, 1.2, 1.8)]
    first = spans_in_chunk(spans, 0.0, 0.67)
    second = spans_in_chunk(spans, 0.67, 0.67)
    assert [s[:2] for s in first] == [(0, 3), (4, 10)]
    assert [(a, b) for a, b, *_ in second] == [(11, 18)] and abs(second[0][2] - (1.2 - 0.67)) < 1e-9
    assert spans_in_chunk(spans, 2.0, 0.67) == []


def make_player():
    from pointread.player import Clip, Player
    p = Player.__new__(Player)                  # no sound device: drive the callback by hand
    p.sr, p.paused, p._lock = 1000, False, threading.Lock()
    p._queue, p._current, p._events = collections.deque(), None, collections.deque()
    p.expect_more, p.gaps, p.gap_s, p._in_gap = False, 0, 0.0, False
    p.rebuffer_s = 0.0
    p.Clip = Clip
    return p


def test_gaps_are_counted_only_while_a_reading_expects_more_audio():
    p = make_player()
    out = np.zeros((100, 1), np.float32)
    p._callback(out, 100, None, None)           # nothing playing, nothing expected: not a gap
    assert p.gaps == 0
    p.expect_more = True
    p._queue.append(p.Clip(np.ones(150, np.float32)))
    p._callback(out, 100, None, None)           # 100 of 150 samples
    p._callback(out, 100, None, None)           # 50 left, then starved for 50 samples
    p._callback(out, 100, None, None)           # still starved: same gap
    assert p.gaps == 1 and abs(p.gap_s - 0.15) < 1e-9
    p._queue.append(p.Clip(np.ones(100, np.float32)))
    p._callback(out, 100, None, None)           # audio again
    p._callback(out, 100, None, None)           # starved again: a second gap
    assert p.gaps == 2
    p.paused = True
    p._callback(out, 100, None, None)           # paused: never a gap
    assert p.gaps == 2


def test_after_a_gap_playback_waits_for_enough_audio():
    p = make_player()
    p.rebuffer_s = 0.3                          # 300 samples at this test's 1000 Hz
    out = np.zeros((100, 1), np.float32)
    p.expect_more = True
    p._queue.append(p.Clip(np.ones(100, np.float32)))
    p._callback(out, 100, None, None)           # the first clip plays at once: no rebuffer at the start
    assert out[:, 0].sum() == 100
    p._callback(out, 100, None, None)           # starved: a gap
    assert p.gaps == 1
    p._queue.append(p.Clip(np.ones(100, np.float32)))
    p._callback(out, 100, None, None)           # only 0.1 s queued: keep waiting, same gap
    assert out[:, 0].sum() == 0 and p.gaps == 1
    p._queue.append(p.Clip(np.ones(200, np.float32)))
    p._callback(out, 100, None, None)           # 0.3 s queued: play again
    assert out[:, 0].sum() == 100 and p.gaps == 1
    p._callback(out, 100, None, None)
    p._callback(out, 100, None, None)           # 300 samples played without a new gap
    assert p.gaps == 1
    p._callback(out, 100, None, None)           # starved again
    p._queue.append(p.Clip(np.ones(50, np.float32)))
    p.expect_more = False                       # the reading is complete: play what is left
    p._callback(out, 100, None, None)
    assert out[:, 0].sum() == 50


def test_refine_spans_updates_queued_chunks_in_place():
    from pointread.tts import refine_spans
    sr = 24000
    text = "Alpha beta gamma delta."
    audio = np.zeros(int(sr * 2.4), np.float32)
    audio[int(sr * 0.2):int(sr * 2.2)] = 0.3                 # speech from 0.2 s to 2.2 s
    first, second = [("stale",)], [("stale",)]
    chunks = [(first, 0.0, 1.2), (second, 1.2, 1.2)]        # two chunks already queued
    spans = refine_spans(chunks, text, text, audio, sr)
    assert [text[a:b] for a, b, *_ in spans] == ["Alpha", "beta", "gamma", "delta"]
    assert abs(spans[0][2] - 0.2) < 0.02                     # starts where speech starts
    assert spans[-1][3] <= 2.2 + 0.02                        # ends where speech ends
    words_in = lambda lst: [text[a:b] for a, b, *_ in lst]
    assert words_in(first) + words_in(second) == ["Alpha", "beta", "gamma", "delta"]   # same lists, refilled
    assert all(ts >= 0 for _, _, ts, _ in second)            # times relative to each chunk
