import numpy as np

from pointread import recorder
from pointread.recorder import SR, check, trim_silence


def speech(seconds=12.0, level=0.3, noise=0.002, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    # bursts of "syllables" with gaps, over faint room noise
    env = (np.sin(2 * np.pi * 3 * t) > 0).astype(np.float32)
    return (level * env * np.sin(2 * np.pi * 180 * t) + noise * rng.standard_normal(len(t))).astype(np.float32)


def test_good_recording_passes():
    q = check(speech())
    assert q.ok, q.problems
    assert 11 < q.seconds < 13


def test_problems_are_explained():
    assert any("Too short" in p for p in check(speech(seconds=3)).problems)
    assert any("Too quiet" in p for p in check(speech(level=0.01, noise=0.0005)).problems)
    loud = np.clip(speech(level=1.5), -1, 1)
    assert any("Too loud" in p for p in check(loud).problems)
    assert any("background noise" in p for p in check(speech(noise=0.12)).problems)
    assert check(np.zeros(0)).problems == ["Nothing was recorded."]


def test_trim_silence_keeps_speech_and_a_pad():
    a = np.concatenate([np.zeros(SR * 2, np.float32), speech(seconds=5), np.zeros(SR * 3, np.float32)])
    out = trim_silence(a)
    assert 5.0 <= len(out) / SR <= 5.8


def test_save_list_delete(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    recorder.save_clip("Zoé's voice!", "neutral", speech(), "fr")
    recorder.save_clip("Zoé's voice!", "dreamy", speech(seed=1), "fr")
    voices = recorder.list_voices()
    assert len(voices) == 1 and voices[0]["name"] == "Zoés voice"
    assert set(voices[0]["clips"]) == {"neutral", "dreamy"}
    assert voices[0]["clips"]["neutral"]["text"] == recorder.READ_TEXT["fr"]
    recorder.delete_voice("Zoés voice")
    assert recorder.list_voices() == []
