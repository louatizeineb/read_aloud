import pytest

from pointread.normalize import normalize, roman_to_int
from pointread.text import clean_for_speech


def en(t):
    return normalize(t, "en")


def fr(t):
    return normalize(t, "fr")


# --- English -------------------------------------------------------------------

@pytest.mark.parametrize("raw, spoken", [
    ("at 9:30 today", "at nine thirty today"),
    ("at 9:05 today", "at nine oh five today"),
    ("at 10:00 today", "at ten o'clock today"),
    ("at 10:00 pm", "at ten P M"),
    ("at 7:45 a.m. sharp", "at seven forty-five A M sharp"),
    ("at 23:15", "at twenty-three fifteen"),
])
def test_times_en(raw, spoken):
    assert en(raw) == spoken


def test_iso_date_en():
    assert en("On 2026-11-30 we ship.") == "On November thirtieth, twenty twenty-six we ship."
    assert en("Code 2026-13-45 stays.") == "Code 2026-13-45 stays."


@pytest.mark.parametrize("raw, spoken", [
    ("a 5 km run", "a 5 kilometer run"),
    ("ran 5 km today", "ran 5 kilometers today"),
    ("1 km away", "1 kilometer away"),
    ("it was 25°C", "it was 25 degrees Celsius"),
    ("weighs 3.5kg", "weighs 3.5 kilograms"),
    ("at 120 km/h", "at 120 kilometers per hour"),
    ("a 16 GB card", "a 16 gigabyte card"),
    ("add 2.5 L water", "add 2.5 liters water"),
    ("about 200 ms", "about 200 milliseconds"),
])
def test_units_en(raw, spoken):
    assert en(raw) == spoken


def test_units_need_a_number_and_a_boundary():
    assert en("I'm 5 minutes away") == "I'm 5 minutes away"  # "m" + "inutes" is not metres
    assert en("the 5G network") == "the 5G network"
    assert en("km is a unit") == "km is a unit"


@pytest.mark.parametrize("raw, spoken", [
    ("Chapter IV begins", "Chapter four begins"),
    ("after World War II ended", "after World War two ended"),
    ("Louis XIV ruled", "Louis the fourteenth ruled"),
    ("Pope John XXIII said", "Pope John the twenty-third said"),
    ("IV. Results", "Four. Results"),
    ("I think I can", "I think I can"),                # pronoun stays
    ("Henry V was king", "Henry V was king"),          # single letter: left to the voice
])
def test_roman_numerals_en(raw, spoken):
    assert en(raw) == spoken


def test_roman_to_int():
    assert [roman_to_int(r) for r in ("II", "IV", "IX", "XIV", "XIX", "XL", "XC", "CXII")] == \
        [2, 4, 9, 14, 19, 40, 90, 112]


def test_email_en():
    assert en("Write to john.doe@example.com today") == "Write to john dot doe at example dot com today"


def test_paths_en():
    assert en(r"Open C:\Users\me\docs\report.txt now") == "Open report dot txt now"
    assert en("Edit ~/projects/app/config.yaml first") == "Edit config dot yaml first"
    assert en("Read and/or write") == "Read and/or write"


def test_domains_en():
    assert en("Visit example.com today") == "Visit example dot com today"
    assert en("See docs.python.org now") == "See docs dot python dot org now"
    assert en("Use e.g. this") == "Use e.g. this"


def test_saint_street_doctor_drive():
    assert en("St. Paul lives on Main St. near Elm Dr. with Dr. Smith.") == \
        "Saint Paul lives on Main Street near Elm Drive with Doctor Smith."


def test_left_to_the_voice_en():
    # misaki already reads these well; normalize must not touch them
    for t in ("It costs $4.50.", "In the 1990s.", "On the 3rd floor.", "NASA and the FBI.", "12% of 3.14."):
        assert en(t) == t


# --- French --------------------------------------------------------------------

@pytest.mark.parametrize("raw, spoken", [
    ("Il coûte 4,50 €.", "Il coûte 4 euros 50."),
    ("Il coûte 1 200 $.", "Il coûte 1200 dollars."),
    ("Prix : 3 €", "Prix : 3 euros"),
])
def test_money_fr(raw, spoken):
    assert fr(raw) == spoken


@pytest.mark.parametrize("raw, spoken", [
    ("le 1er mai", "le premier mai"),
    ("la 1re fois", "la première fois"),
    ("le 2e jour", "le deuxième jour"),
    ("le 21ème siècle", "le vingt et unième siècle"),
    ("au XIXe siècle", "au dix-neuvième siècle"),
    ("François Ier régna", "François premier régna"),
])
def test_ordinals_fr(raw, spoken):
    assert fr(raw) == spoken


@pytest.mark.parametrize("raw, spoken", [
    ("à 9h30", "à 9 heures 30"),
    ("à 14 h 05", "à 14 heures 5"),
    ("à 9h", "à 9 heures"),
    ("à 1h15", "à 1 heure 15"),
])
def test_times_fr(raw, spoken):
    assert fr(raw) == spoken


def test_dates_fr():
    assert fr("Le 30/11/2026, rien.") == "Le 30 novembre 2026, rien."
    assert fr("Le 1/5/2026.") == "Le premier mai 2026."


def test_roman_fr():
    assert fr("chapitre IV et Louis XIV") == "chapitre 4 et Louis 14"
    assert fr("la Seconde Guerre II") == "la Seconde Guerre 2"


def test_misc_fr():
    assert fr("Il fait 25 °C.") == "Il fait 25 degrés Celsius."
    assert fr("Écrivez à marie.dupont@exemple.fr") == "Écrivez à marie point dupont arobase exemple point fr"


# --- through clean_for_speech ---------------------------------------------------

def test_clean_uses_normalize():
    assert clean_for_speech("Meet Dr. Smith at 10:00 [3].", "en") == "Meet Doctor Smith at ten o'clock."
    assert clean_for_speech("Rendez-vous à 9h30.", "fr") == "Rendez-vous à 9 heures 30."


@pytest.mark.parametrize("raw, spoken", [
    ("first lit on 2 March 1852.", "first lit on the second of March 1852."),
    ("before 15 January.", "before the fifteenth of January."),
    ("on March 2, 1852.", "on March second, 1852."),
    ("CORRAN, 30 Nov 2026.", "Corran, the thirtieth of November 2026."),
    ("in Nov 2026 we", "in November 2026 we"),
    ("in March 2027 we", "in March 2027 we"),
    ("at 9:30 on May 5th", "at nine thirty on May fifth"),
])
def test_dates_en(raw, spoken):
    assert en(raw) == spoken


def test_caps_words_en():
    assert en("BREAKING NEWS from LONDON") == "Breaking NEWS from London"
    assert en("the HTML and HTTPS specs") == "the HTML and HTTPS specs"


# --- units, ranges, symbols, paths seen in real chat text (issue reported 1 Dec) ---------

@pytest.mark.parametrize("raw, spoken", [
    ("capped at 45 W, so", "capped at 45 watts, so"),
    ("first audio after 0.57 s here", "first audio after 0.57 seconds here"),
    ("it took 12s to load", "it took 12 seconds to load"),
    ("in the 1990s and the 80s", "in the 1990s and the 80s"),        # decades stay decades
    ("unload after 10 min idle", "unload after 10 minutes idle"),
    ("about 350ms later", "about 350 milliseconds later"),
    ("1 s exactly", "1 second exactly"),
    ("runs at 60 fps", "runs at 60 frames per second"),
])
def test_more_units_en(raw, spoken):
    assert en(raw) == spoken


@pytest.mark.parametrize("raw, spoken", [
    ("about 1.2–1.5× real time", "about 1.2 to 1.5 times real time"),
    ("between 19:52–20:02 yesterday", "between nineteen fifty-two to twenty oh two yesterday"),
    ("wait 3-4 minutes", "wait 3 to 4 minutes"),
    ("a 1920×1080 screen", "a 1920 by 1080 screen"),
    ("it is 4x faster", "it is 4 times faster"),
    ("RAM ≈2.3 GB", "RAM about 2.3 gigabytes"),
    ("2.3 GB → 97 MB", "2.3 gigabytes to 97 megabytes"),
    ("≥ 5 GB free", "at least 5 gigabytes free"),
    ("On 2026-11-30 we", "On November thirtieth, twenty twenty-six we"),   # ISO dates still dates
])
def test_ranges_and_symbols_en(raw, spoken):
    assert en(raw) == spoken


def test_env_paths_and_glued_inline_code():
    assert en(r"they're in%LOCALAPPDATA%\PointRead\logs. Done") == "they're in logs. Done"
    assert en("the app;engine-kokoro is") == "the app; engine-kokoro is"
    assert en("set %APPDATA% first") == "set app data first"
    assert en(r"open $env:LOCALAPPDATA\PointRead\logs\pointread.log now") == "open pointread dot log now"


@pytest.mark.parametrize("raw, spoken", [
    ("limité à 45 W.", "limité à 45 watts."),
    ("après 0,57 s.", "après 0,57 secondes."),
    ("entre 1,2–1,5× le temps réel", "entre 1,2 à 1,5 fois le temps réel"),
    ("il reste ≈8 Go", "il reste environ 8 gigaoctets"),
])
def test_units_ranges_fr(raw, spoken):
    assert fr(raw) == spoken


def test_written_forms_are_read_as_spoken():
    from pointread.text import clean_for_speech as c
    assert c("Form the possessive singular of nouns with ’s.") == "Form the possessive singular of nouns with apostrophe s."
    assert c("the s’ ending") == "the s apostrophe ending"
    assert c("it’s Charles’s book, the boys’ toys") == "it’s Charles’s book, the boys’ toys"   # real possessives untouched
    assert c("See pp. 3–5, p. 12, Fig. 2 and Ch. 4.") == "See pages 3 to 5, page 12, figure 2 and chapter 4."
    assert c("a ≠ b and 3 + 4 = 7") == "a is not equal to b and 3 + 4 equals 7"
    assert c("x² and 10³ and 2⁸") == "x squared and 10 cubed and 2 to the power of 8"
    assert c("a 50 m² room, as shown¹ here") == "a 50 square meters room, as shown here"
    assert c("C# and Rule #1; 5 ft 2 in tall") == "C sharp and Rule number 1; 5 feet 2 inches tall"
    assert c("the p.m. show, I use it in the box") == "the p.m. show, I use it in the box"
    assert c("Voir p. 12, fig. 3, n° 5 et § 4.", "fr") == "Voir page 12, figure 3, numéro 5 et paragraphe 4."


def test_lines_in_capitals_are_read_as_words():
    from pointread.text import clean_for_speech as c
    assert c("ELEMENTARY RULES OF USAGE") == "Elementary rules of usage"
    assert c("CHAPTER IV THE RETURN") == "Chapter four the return"
    assert c("NASA and the FBI") == "NASA and the FBI"
