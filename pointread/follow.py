"""Following the reading on screen: hide the highlight while the user scrolls, scroll the
page when the reading runs past the bottom, and don't fight a user who scrolled elsewhere.

Pure logic, fed with observations by the app (every highlight refresh): which sentence is
being read, the top of its first box on screen, and where it is relative to the visible
area. Nothing here touches UI Automation, so it is unit-tested directly.

Rules (asked for on 1 Dec):
- the sentence's box moving without us scrolling means the user is scrolling: hide the
  highlight until the page has been still for SETTLE_S;
- if the user stopped with the reading out of view, they're looking elsewhere: stay hidden
  and don't scroll back; following resumes as soon as the reading is (even partly) in view
  again, or by itself after RETURN_S without scrolling (the page goes back to the reading);
- otherwise, a sentence running past the bottom (or off screen) is scrolled to the top.
"""
from __future__ import annotations

SETTLE_S = 0.45     # the page must be still this long after the user scrolls
OURS_S = 0.8        # movement within this long after our own scroll is ours
MOVE_PX = 4         # smaller moves are layout jitter, not scrolling
RETRY_S = 0.6       # an app that did not scroll far enough gets asked again after this long...
RETURN_S = 6.0      # a user parked elsewhere this long without scrolling: go back to the reading
MAX_TRIES = 4       # ...but only this many times per sentence


class Follower:
    def __init__(self):
        self.idx = None
        self.y = None
        self.where = None               # where this sentence was at the last observation
        self.user_at = float("-inf")    # last time the user moved the page
        self.ours_at = float("-inf")    # last time we scrolled
        self.away = False               # the user parked the view somewhere else
        self.user_moved = False         # the user moved the page since the reading was last in view
        self.tries: dict[int, int] = {}

    def observe(self, now: float, idx: int, y: int | None, where: str) -> tuple[bool, bool]:
        """(show the highlight, scroll to the sentence now).

        where: "in" (fully visible), "below" / "above" (cut off by the visible area's edge),
        "off" (the app gives no boxes: scrolled out), "unknown" (can't tell: never scroll)."""
        same = idx == self.idx
        moved = same and y is not None and self.y is not None and abs(y - self.y) > MOVE_PX
        # a fast scroll can take the sentence out of view between two looks: no box to compare
        left_view = same and self.where == "in" and where in ("off", "above", "below")
        if (moved or left_view) and now - self.ours_at > OURS_S:
            self.user_at, self.user_moved = now, True
        if y is not None or not same:
            self.idx, self.y = idx, y
        self.where = where
        if now - self.user_at < SETTLE_S:
            return False, False                 # the user is scrolling
        if where in ("in", "unknown"):
            self.away = self.user_moved = False
            return True, False
        if self.user_moved:                     # the user took the reading out of view
            self.away, self.user_moved = True, False
        if self.away and (where in ("above", "below") or now - self.user_at >= RETURN_S):
            self.away = False                   # back near the reading, or left alone long enough
            self.tries.pop(idx, None)
        if self.away:
            return False, False
        if now - self.ours_at < RETRY_S or self.tries.get(idx, 0) >= MAX_TRIES:
            return where == "above", False      # wait for our scroll to land (or give up)
        self.tries[idx] = self.tries.get(idx, 0) + 1
        return False, True

    def scrolled(self, now: float) -> None:
        self.ours_at = now
        self.y = None                           # the next box position is the new baseline
