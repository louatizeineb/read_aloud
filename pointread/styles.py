"""Speaking styles as written instructions (for engines that follow them, like Qwen3-TTS 1.7B).

Wording comes from the model comparison (spikes/bench/cases.py), where these
produced audibly different readings.
"""
from __future__ import annotations

INSTRUCT = {
    "neutral": "",
    "dreamy": "Speak softly and slowly, in a dreamy, airy, wistful tone, as if lost in a pleasant daydream.",
    "sexy": "Speak in a low, warm, breathy and intimate voice, slow and smooth, close to the microphone.",
    "serious": "Speak in a calm, serious and authoritative tone, steady and measured, like a news anchor.",
    "engaging": "Speak like a lively, warm storyteller: expressive, energetic, with natural emphasis and smiles.",
}


def pace_words(speed: float) -> str:
    """Qwen has no speed control; pace words in the instruction steer it roughly.
    Measured (spikes/bench/qwen_tuning.py, median of 5): "very slowly" 1.35x longer,
    "slowly" 1.12x, "quickly" 0.96x, "very quickly" 0.88x. So the slider maps to
    these steps, and the UI says it's approximate."""
    if speed <= 0.75:
        return "Speak very slowly."
    if speed <= 0.9:
        return "Speak slowly."
    if speed >= 1.25:
        return "Speak very quickly."
    if speed >= 1.1:
        return "Speak quickly."
    return ""


def instruction(style: str, intensity: float = 0.5, custom: str = "") -> str:
    """The instruction for a style at an intensity (0..1), plus the user's own words."""
    base = INSTRUCT.get(style, "")
    if base:
        if intensity < 0.35:
            base = "Subtly, without exaggerating: " + base[0].lower() + base[1:]
        elif intensity > 0.7:
            base = "Strongly and unmistakably: " + base[0].lower() + base[1:]
    custom = (custom or "").strip()
    return " ".join(x for x in (base, custom) if x)
