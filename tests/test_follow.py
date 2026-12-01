"""Following the reading: hide while the user scrolls, scroll when reading runs off the page."""
from pointread.follow import MAX_TRIES, OURS_S, RETURN_S, SETTLE_S, Follower


def test_reading_in_view_is_shown_and_never_scrolled():
    f = Follower()
    assert f.observe(0.0, 0, 300, "in") == (True, False)
    assert f.observe(0.2, 0, 300, "in") == (True, False)
    assert f.observe(0.4, 1, 340, "in") == (True, False)      # next sentence, lower: not scrolling


def test_reading_past_the_bottom_scrolls_once_then_shows():
    f = Follower()
    f.observe(0.0, 5, 900, "in")
    assert f.observe(1.0, 6, 990, "below") == (False, True)   # runs past the bottom: scroll
    f.scrolled(1.0)
    assert f.observe(1.1, 6, 120, "in") == (True, False)       # our own jump is not the user scrolling
    assert f.observe(1.3, 6, 120, "in") == (True, False)


def test_user_scrolling_hides_until_the_page_is_still():
    f = Follower()
    f.observe(0.0, 3, 500, "in")
    assert f.observe(0.15, 3, 420, "in") == (False, False)     # the box moved by itself: the user scrolls
    assert f.observe(0.30, 3, 350, "in") == (False, False)
    assert f.observe(0.30 + SETTLE_S + 0.01, 3, 350, "in") == (True, False)   # still again, in view


def test_user_who_scrolled_away_is_not_pulled_back_until_they_return():
    f = Follower()
    f.observe(0.0, 3, 500, "in")
    f.observe(0.15, 3, 200, "in")                               # scrolling...
    t = 0.15 + SETTLE_S + 0.01
    assert f.observe(t, 3, None, "off") == (False, False)       # stopped elsewhere: hidden, no scroll
    assert f.observe(t + 2, 4, None, "off") == (False, False)
    assert f.observe(t + 3, 5, None, "off") == (False, False)
    assert f.observe(t + 4, 5, 450, "in") == (True, False)      # back to the reading: follow again
    assert f.observe(t + 5, 6, 1000, "below") == (False, True)


def test_an_app_that_does_not_scroll_is_not_asked_forever():
    f = Follower()
    f.observe(0.0, 1, 900, "in")
    assert f.observe(0.1, 2, None, "off")[1] is True
    f.scrolled(0.1)
    asked = 0
    for k in range(20):
        now = 0.1 + OURS_S + k * 0.5
        if f.observe(now, 2, None, "off")[1]:
            asked += 1
            f.scrolled(now)
    assert asked == MAX_TRIES - 1                                # MAX_TRIES for this sentence in all


def test_unknown_position_is_drawn_as_before():
    f = Follower()
    assert f.observe(0.0, 0, None, "unknown") == (True, False)


def test_a_fast_scroll_that_takes_the_sentence_out_of_view_is_the_user():
    f = Follower()
    f.observe(0.0, 8, 600, "in")
    assert f.observe(0.15, 8, None, "off") == (False, False)    # gone between two looks: the user
    assert f.observe(0.15 + SETTLE_S + 0.1, 8, None, "off") == (False, False)   # and not pulled back
    assert f.away


def test_coming_back_near_the_reading_resumes_following():
    f = Follower()
    f.observe(0.0, 3, 500, "in")
    f.observe(0.15, 3, None, "off")                             # scrolled away
    t = 0.15 + SETTLE_S + 0.1
    assert f.observe(t, 3, None, "off") == (False, False)
    assert f.observe(t + 1, 3, 1000, "below") == (False, False)  # the user is scrolling back...
    assert f.observe(t + 1 + SETTLE_S + 0.1, 3, 1000, "below") == (False, True)  # ...cut at the bottom: turn the page


def test_left_alone_long_enough_the_page_goes_back_to_the_reading():
    f = Follower()
    f.observe(0.0, 3, 500, "in")
    f.observe(0.15, 3, None, "off")
    assert f.observe(0.15 + RETURN_S - 0.5, 4, None, "off") == (False, False)
    assert f.observe(0.15 + RETURN_S + 0.1, 4, None, "off") == (False, True)
