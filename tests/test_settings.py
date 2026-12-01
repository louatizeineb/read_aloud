import json

from pointread.settings import DEFAULT_COLORS, Settings, rgba


def test_missing_file_gives_defaults(tmp_path):
    s = Settings.load(tmp_path / "settings.json")
    assert s == Settings()


def test_roundtrip_survives_restart(tmp_path):
    p = tmp_path / "PointRead" / "settings.json"
    s = Settings(voice_en="bm_george", speed=1.25, hotkey="right_ctrl",
                 custom_blend={"a": "af_sky", "b": "am_michael", "weight": 0.3})
    s.colors["word"] = "#00FF0080"
    s.save(p)
    again = Settings.load(p)
    assert again == s
    assert not p.with_suffix(".tmp").exists()


def test_bad_values_fall_back(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"speed": "fast", "hotkey": "shift", "voice_en": 42, "unknown": 1,
                             "colors": {"word": "orange", "sentence": "#112233"},
                             "custom_blend": {"a": "af_sky", "weight": 7}}), encoding="utf-8")
    s = Settings.load(p)
    assert s.speed == 1.0 and s.hotkey == "ctrl" and s.voice_en == "af_heart"
    assert s.colors["word"] == DEFAULT_COLORS["word"] and s.colors["sentence"] == "#112233"
    assert s.custom_blend == {"a": "af_sky", "b": "af_bella", "weight": 1.0}


def test_speed_is_clamped(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"speed": 9}), encoding="utf-8")
    assert Settings.load(p).speed == 2.0


def test_corrupt_file_is_kept_aside(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("{not json", encoding="utf-8")
    assert Settings.load(p) == Settings()
    assert (tmp_path / "settings.broken.json").exists()


def test_rgba():
    assert rgba("#FF960080") == (255, 150, 0, 128)
    assert rgba("#112233") == (17, 34, 51, 255)


def test_style_and_window_settings(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"style": "dreamy", "style_intensity": 3, "engine": "nope",
                             "custom_style": "like a bedtime story", "voice_en": "my:Zoé"}), encoding="utf-8")
    s = Settings.load(p)
    assert (s.style, s.style_intensity, s.engine) == ("dreamy", 1.0, "kokoro")
    assert s.custom_style == "like a bedtime story" and s.voice_en == "my:Zoé"
    assert s.show_window_at_start is True


def test_old_ten_minute_qwen_idle_becomes_thirty(tmp_path):
    import json
    from pointread.settings import Settings
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"qwen_idle_minutes": 10.0}), encoding="utf-8")   # a file from before version 2
    assert Settings.load(p).qwen_idle_minutes == 30
    p.write_text(json.dumps({"qwen_idle_minutes": 5.0}), encoding="utf-8")    # a value someone chose is kept
    assert Settings.load(p).qwen_idle_minutes == 5
    p.write_text(json.dumps({"qwen_idle_minutes": 10.0, "version": 2}), encoding="utf-8")
    assert Settings.load(p).qwen_idle_minutes == 10                           # chosen after the migration
