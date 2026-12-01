"""Engine processes: protocol, host, client, using the model-free fake engine."""
import io
import os
import sys
import time

import numpy as np
import pytest

from pointread.engines.client import EngineClient, EngineDied, EngineError
from pointread.engines.protocol import FrameWriter, ProtocolError, read_frame


def test_protocol_roundtrip():
    buf = io.BytesIO()
    w = FrameWriter(buf)
    pcm = np.arange(5, dtype=np.float32).tobytes()
    w.send({"ev": "chunk", "id": 3, "words": [["héllo", 0.0, 0.5]]}, pcm)
    w.send({"op": "ping"})
    buf.seek(0)
    msg, payload = read_frame(buf)
    assert msg == {"ev": "chunk", "id": 3, "words": [["héllo", 0.0, 0.5]]}
    assert np.frombuffer(payload, dtype=np.float32).tolist() == [0, 1, 2, 3, 4]
    assert read_frame(buf) == ({"op": "ping"}, b"")
    assert read_frame(buf) is None


def test_protocol_rejects_truncated_frames():
    buf = io.BytesIO()
    FrameWriter(buf).send({"ev": "x"}, b"1234")
    data = buf.getvalue()[:-2]
    with pytest.raises(ProtocolError):
        read_frame(io.BytesIO(data))


@pytest.fixture
def fake(tmp_path):
    events = []
    c = EngineClient("fake", sys.executable, on_event=lambda ev, msg: events.append(ev),
                     log_path=tmp_path / "engine.log")
    c.events = events
    yield c
    c.stop()


def test_stream_chunks_and_words(fake):
    chunks = list(fake.stream({"text": "one two three four five six", "chunks": 3, "chunk_s": 0.2}))
    assert len(chunks) == 3
    assert all(a.dtype == np.float32 and len(a) == int(24000 * 0.2) for a, _ in chunks)
    assert [w[0] for _, ws in chunks for w in ws] == ["one", "two", "three", "four", "five", "six"]
    assert fake.state == "ready" and "ready" in fake.events
    assert fake.info["voices"] == ["beep"]


def test_synth_joins_chunks_keeping_request_relative_word_times(fake):
    audio, words = fake.synth({"text": "a b c d", "chunks": 2, "chunk_s": 0.5})
    assert len(audio) == 24000
    assert [round(t, 2) for _, t, _ in words] == [0.0, 0.25, 0.5, 0.75]   # measured from the request start


def test_cancel_stops_a_long_request(fake):
    t = time.monotonic()
    got = []
    stop = {"now": False}
    for audio, _ in fake.stream({"text": "long", "chunks": 50, "chunk_s": 0.1, "delay": 0.05},
                                cancelled=lambda: stop["now"]):
        got.append(audio)
        if len(got) == 2:
            stop["now"] = True
    assert len(got) == 2 and time.monotonic() - t < 3
    # the engine is still usable afterwards
    assert len(list(fake.stream({"text": "again", "chunks": 1}))) == 1


def test_request_error_does_not_kill_the_engine(fake):
    with pytest.raises(EngineError, match="fake failure"):
        list(fake.stream({"text": "FAIL"}))
    assert len(list(fake.stream({"text": "fine", "chunks": 1}))) == 1


def test_crash_is_reported_and_next_request_restarts(fake):
    with pytest.raises(EngineDied):
        list(fake.stream({"text": "CRASH", "chunks": 3}))
    deadline = time.monotonic() + 5
    while "died" not in fake.events and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "died" in fake.events and fake.state == "failed"
    first_pid = fake.pid
    assert len(list(fake.stream({"text": "back", "chunks": 1}))) == 1   # restarted on demand
    assert fake.state == "ready" and fake.pid != first_pid


def test_engine_that_cannot_start_reports_why(tmp_path):
    c = EngineClient("fake", sys.executable, log_path=tmp_path / "e.log",
                     extra_env={"POINTREAD_FAKE_FAIL_START": "1"})
    try:
        with pytest.raises(EngineError, match="refused to start"):
            list(c.stream({"text": "x"}, ready_timeout=20))
        assert c.state == "failed"
    finally:
        c.stop()


def test_stop_ends_the_process(fake):
    list(fake.stream({"text": "x", "chunks": 1}))
    import psutil
    pid = fake.pid
    fake.stop()
    assert fake.state == "stopped" and fake.pid is None
    assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE


def test_idle_seconds(fake):
    list(fake.stream({"text": "x", "chunks": 1}))
    time.sleep(0.3)
    assert fake.idle_seconds() >= 0.25


def test_styles_instruction():
    from pointread.styles import instruction
    assert instruction("neutral") == ""
    from pointread.styles import LEVELS
    for style, words in LEVELS.items():          # two real levels per style, chosen by measurement
        assert instruction(style, 0.1) == words["subtle"]
        assert instruction(style, 0.5) == instruction(style, 0.9) == words["strong"]
        assert words["subtle"] != words["strong"]
    assert "特别" in instruction("dreamy", 0.9) and "news anchor" in instruction("serious", 0.9)
    assert instruction("neutral", 0.5, "whispering") == "whispering"
    assert instruction("engaging", 0.5, "like a radio host").endswith("like a radio host")


def test_hung_engine_is_killed_with_its_children(tmp_path):
    import psutil
    c = EngineClient("fake", sys.executable, log_path=tmp_path / "e.log", extra_env={"POINTREAD_FAKE_HANG": "1"})
    c.start()
    time.sleep(1.5)                                   # let the launcher start the real interpreter
    tree = [psutil.Process(c.pid), *psutil.Process(c.pid).children(recursive=True)]
    c.stop(timeout=1)                                 # it never answers "shutdown"
    time.sleep(0.5)
    alive = [p.pid for p in tree if p.is_running() and p.status() != psutil.STATUS_ZOMBIE]
    assert alive == [], f"left running: {alive}"


def test_pace_words_steps():
    from pointread.styles import pace_words
    assert [pace_words(s) for s in (0.5, 0.75, 0.85, 1.0, 1.1, 1.3, 2.0)] == [
        "语速非常慢。", "语速非常慢。", "语速放慢。", "", "语速加快。", "语速非常快。", "语速非常快。"]


def test_qwen_request_carries_style_and_pace_but_not_for_clones(tmp_path):
    from pointread.engines.manager import EngineManager
    from pointread.settings import Settings
    st = Settings(style="dreamy", style_intensity=0.1, speed=0.8, qwen_voice="qwen:Ryan")   # strong regardless
    m = EngineManager(st, on_event=lambda *a: None, log_dir=tmp_path)
    m.client = type("C", (), {"name": "qwen"})()          # pretend Qwen is the engine
    req = m.request("Hello there.", "en")
    assert req["voice"] == "qwen:Ryan"
    from pointread.styles import LEVELS
    assert req["instruct"].startswith(LEVELS["dreamy"]["strong"]) and req["instruct"].endswith("语速放慢。")
    st.qwen_voice = "my:Zoe"
    assert "instruct" not in m.request("Hello there.", "en")   # clones take no instruction
    m.client.name = "kokoro"
    k = m.request("Hello.", "en")
    assert k["speed"] == 0.8 and k["voice"] == st.voice_en and "instruct" not in k


def test_style_speaker_overrides_the_qwen_voice_for_that_style_only(tmp_path):
    from pointread.engines.manager import EngineManager
    from pointread.settings import Settings
    st = Settings(engine="qwen", qwen_voice="qwen:Serena", style="serious",
                  style_speakers={"serious": "qwen:Ryan", "dreamy": "bad value", "nope": "qwen:Ryan"})
    st._validate()
    assert st.style_speakers == {"serious": "qwen:Ryan"}          # invalid entries dropped
    m = EngineManager(st, on_event=lambda *a: None, log_dir=tmp_path)
    m.client = type("C", (), {"name": "qwen"})()
    assert m.request("Hi.", "en")["voice"] == "qwen:Ryan"
    st.style = "dreamy"
    assert m.request("Hi.", "en")["voice"] == "qwen:Serena"
    st.style, st.qwen_voice = "serious", "my:Zoe"                 # your own voice: never overridden
    assert m.request("Hi.", "en")["voice"] == "my:Zoe"
