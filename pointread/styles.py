"""Speaking styles as written instructions (for engines that follow them, like Qwen3-TTS 1.7B).

Chosen by measurement (issue #3, spikes/bench/style_variants.py): four wordings per
style were rendered with two speakers (Serena, Ryan), 3 takes each, and scored by
how far they move the voice from neutral (rate, pitch, pitch range, loudness,
pauses, brightness), in units of the take-to-take spread (> 2 = clearly different).
Worst of the two speakers, per wording:

    style      long English  short English  Chinese  Chinese "very"
    dreamy        2.8            3.5          2.9        3.7
    sexy          2.1            4.6          3.7        4.9
    serious       3.1            0.9          2.0        1.5
    engaging      2.3            2.1          2.6        3.6

Qwen's own examples are short Chinese instructions; for three styles the Chinese
wording with 特别/非常 ("very") moves the voice the most. The text itself stays in
its language (the language is passed separately).

Intensity: the milder wordings below are NOT reliably milder (spikes/bench/style_final.py:
subtle < strong in only 11 of 16 speaker/language/style cases; for Serena the "subtle"
sexy wording moved the voice more than the strong one). So Qwen always uses the strong
wording, which is clearly different from neutral in all 16 cases (distance 2.6-6.2), and
the window turns the intensity slider off for Qwen. The subtle wordings are kept for
future experiments. (Prefixes like "Subtly..." / "Strongly..." made no difference either.)
"""
from __future__ import annotations

LEVELS = {
    "dreamy": {
        "subtle": "用梦幻、轻柔、缓慢的语气说话，像在做白日梦一样",
        "strong": "用特别梦幻、特别轻柔、非常缓慢的语气说话，像在做白日梦一样",
    },
    "sexy": {
        "subtle": "用低沉、温柔、带气声的亲密语气慢慢地说",
        "strong": "用非常低沉、非常温柔、带明显气声的亲密诱惑的语气慢慢地说",
    },
    "serious": {
        "subtle": "用严肃、冷静、权威的语气说话，像新闻播音员",
        "strong": "Speak in a calm, serious and authoritative tone, steady and measured, like a news anchor.",
    },
    "engaging": {
        "subtle": "用生动、热情、富有表现力的讲故事的语气说话",
        "strong": "用特别生动、非常热情、极富表现力的讲故事的语气说话",
    },
}

# The strong wording of each style (kept for tools that want one instruction per style).
INSTRUCT = {"neutral": "", **{k: v["strong"] for k, v in LEVELS.items()}}


def pace_words(speed: float) -> str:
    """Qwen has no speed control; pace words in the instruction steer it roughly.
    Measured (spikes/bench/pace_chinese.py, Serena, median of 4), neutral style:
    语速非常慢 1.32x longer, 语速放慢 1.23x, 语速加快 0.92x, 语速非常快 0.87x (English
    words: 1.18x / 0.99x). With a style, pace words are mostly ignored (0.89-1.10x):
    the style sets the pace. The window says so."""
    if speed <= 0.75:
        return "语速非常慢。"
    if speed <= 0.9:
        return "语速放慢。"
    if speed >= 1.25:
        return "语速非常快。"
    if speed >= 1.1:
        return "语速加快。"
    return ""


def level(intensity: float) -> str:
    return "subtle" if intensity < 0.5 else "strong"


def instruction(style: str, intensity: float = 0.5, custom: str = "") -> str:
    """The instruction for a style at an intensity (0..1), plus the user's own words."""
    base = LEVELS.get(style, {}).get(level(intensity), "")
    custom = (custom or "").strip()
    return " ".join(x for x in (base, custom) if x)
