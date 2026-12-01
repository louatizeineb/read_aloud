"""Highlight positions: captured-text offsets vs the app's text cursor steps."""
import re

import uiautomation as auto

from pointread import capture

END = auto.TextPatternRangeEndpoint.End


class FakeRange:
    """A text cursor over `tokens` (one step each), like a UIA TextRange. Chrome's PDF
    viewer moves over "\\r\\n" in one step, so a token can be two characters."""

    def __init__(self, tokens, a=0, b=None):
        self.tokens, self.a, self.b = tokens, a, len(tokens) if b is None else b

    def Clone(self):
        return FakeRange(self.tokens, self.a, self.b)

    def Move(self, _unit, n, waitTime=0):
        self.a = self.b = max(0, min(len(self.tokens), self.a + n))
        return n

    def MoveEndpointByUnit(self, endpoint, _unit, n, waitTime=0):
        if endpoint == END:
            self.b = max(self.a, min(len(self.tokens), self.b + n))
        else:
            self.a = max(0, min(self.b, self.a + n))
        return n

    def MoveEndpointByRange(self, endpoint, other, other_endpoint, waitTime=0):
        pos = other.a if other_endpoint != END else other.b
        if endpoint == END:
            self.b = pos
        else:
            self.a = pos

    def GetText(self, n=-1):
        t = "".join(self.tokens[self.a:self.b])
        return t if n < 0 else t[:n]


TEXT = ("The keeper counted ships every evening, and wrote\r\ntheir names in a small blue notebook.\r\n"
        "“We can’t stay here,” she said, looking back at\r\nthe square. Nobody answered her.\r\n"
        "The fence hummed, then it went quiet.\r\nIt was late.")


def target(crlf_one_step: bool) -> capture.Target:
    tokens = re.findall(r"\r\n|.", TEXT, re.S) if crlf_one_step else list(TEXT)
    return capture.Target(text=TEXT, base=FakeRange(tokens))


def test_every_sentence_is_found_when_line_breaks_take_one_step():
    t = target(crlf_one_step=True)
    for m in re.finditer(r"[^.]+\.", TEXT):
        a, b = m.start() + (len(m.group()) - len(m.group().lstrip())), m.end()
        assert t._locate(a, b).GetText() == TEXT[a:b]
    assert t.crlf_units == 1 and t.corrections == 0      # measured once, no fixing needed


def test_ordinary_apps_still_count_characters():
    t = target(crlf_one_step=False)
    a = TEXT.index("Nobody")
    assert t._locate(a, a + 6).GetText() == "Nobody"
    assert t.crlf_units == 2 and t.units(len(TEXT)) == len(TEXT)
