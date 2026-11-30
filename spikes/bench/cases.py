"""Shared test cases for the TTS model comparison (spikes/bench).

Every engine renders the same texts in the same styles, so the outputs can be
compared side by side in out/bench/index.html.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out" / "bench"
RESULTS = OUT / "results"
REFS = OUT / "refs"

TEXTS = {
    "en_story": ("en", "The marmalade lighthouse stood at the edge of the harbour. Every evening, the old keeper "
                       "climbed the hundred and twelve stairs and counted the ships that came home."),
    "en_news": ("en", "On Monday, the island council voted seven to two to restore the lighthouse, at a cost of "
                      "three point two million pounds. Work is due to start next spring."),
    "fr_story": ("fr", "Le lendemain, elle est partie très tôt pour éviter la pluie. Personne ne l'a vue partir, "
                       "et le phare est resté silencieux toute la journée."),
}

# The text the reference ("your voice") clips read: what a user would record in the app.
REF_TEXT = ("Hello, this is my voice. I'm reading this short paragraph so the app can learn how I sound, "
            "the rhythm of my sentences and the colour of my voice.")

STYLES = ["neutral", "dreamy", "sexy", "serious", "engaging"]

# Written instructions (Qwen CustomVoice / VoiceDesign).
INSTRUCT = {
    "neutral": "",
    "dreamy": "Speak softly and slowly, in a dreamy, airy, wistful tone, as if lost in a pleasant daydream.",
    "sexy": "Speak in a low, warm, breathy and intimate voice, slow and smooth, close to the microphone.",
    "serious": "Speak in a calm, serious and authoritative tone, steady and measured, like a news anchor.",
    "engaging": "Speak like a lively, warm storyteller: expressive, energetic, with natural emphasis and smiles.",
}

# Chatterbox has no named styles, only knobs: (exaggeration, cfg_weight). These are guesses to compare.
CHATTERBOX_KNOBS = {
    "neutral": (0.5, 0.5),
    "dreamy": (0.3, 0.3),
    "sexy": (0.4, 0.3),
    "serious": (0.25, 0.6),
    "engaging": (0.9, 0.4),
}

VOICE_DESIGNS = {
    "warm_narrator": "A warm, gentle female narrator in her thirties with a soft, clear voice.",
    "deep_elder": "An older man with a deep, slightly gravelly, calm and kind voice.",
}

LANG_NAMES = {"en": "English", "fr": "French"}
