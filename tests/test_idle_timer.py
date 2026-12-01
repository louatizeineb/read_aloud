"""The 30 ms highlight timer stops when nothing is being read."""
from types import SimpleNamespace

from pointread.app import App


class FakeTimer:
    def __init__(self):
        self.running = True

    def stop(self):
        self.running = False


def test_tick_stops_timer_when_idle():
    fake = SimpleNamespace(session=None, player=SimpleNamespace(busy=False), tick_timer=FakeTimer(),
                           _release_gpu_cache=lambda: None)
    App.tick(fake)
    assert fake.tick_timer.running is False


def test_tick_keeps_running_while_audio_plays():
    fake = SimpleNamespace(session=None, player=SimpleNamespace(busy=True, poll_events=lambda: []),
                           tick_timer=FakeTimer(), _release_gpu_cache=lambda: None,
                           _update_word=lambda: None, _pause_if_minimized=lambda: None)
    App.tick(fake)
    assert fake.tick_timer.running is True
