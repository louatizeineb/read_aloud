from pointread.text import clean_for_speech, guess_lang, looks_like_code, split_sentences
import re


def texts(raw):
    return [s.text for s in split_sentences(raw)]


def test_basic_split():
    assert texts("Hello there. How are you? Fine!") == ["Hello there.", "How are you?", "Fine!"]


def test_abbreviations_do_not_split():
    assert texts("Dr. Smith met Mr. Jones, e.g. at noon. Then left.") == [
        "Dr. Smith met Mr. Jones, e.g. at noon.", "Then left."]


def test_line_breaks_split_headings():
    assert texts("Introduction\nThis is the body. More.") == ["Introduction", "This is the body.", "More."]


def test_offsets_point_into_raw():
    raw = "  First one.   Second one.\r\nThird"
    for s in split_sentences(raw):
        assert raw[s.start:s.end] == s.text


def test_quotes_stay_with_sentence():
    assert texts('"Where were you?" she asked. Ok.') == ['"Where were you?" she asked.', "Ok."]


def test_clean():
    assert clean_for_speech("See [12] https://www.example.com/a/b now") == "See example dot com now"
    assert "for example" in clean_for_speech("Fruit, e.g. apples")


def test_lang():
    assert guess_lang("Le lendemain, elle est partie très tôt.") == "fr"
    assert guess_lang("The next day she left very early.") == "en"


def test_code():
    assert looks_like_code("for (int i = 0; i < n; i++) { a[i] = b[i]; }")
    assert not looks_like_code("This is a perfectly normal sentence, isn't it?")


def test_citation_leaves_no_gap():
    assert clean_for_speech("asked Maria [12].") == "asked Maria."


CHROME_SAMPLE = ("The marmalade lighthouse is where this test starts.\nWhat you need\n• Two eggs\n"
                 "• A cup of flour\n• Some milk\nSteps\n1. Mix everything.\n2. Cook it slowly.\n"
                 "Share\nSubscribe to our newsletter\nEnjoy the result.")  # real Chrome capture


def test_structure_from_chrome_capture():
    sents = split_sentences(CHROME_SAMPLE)
    read = [(s.prefix, s.text, s.kind) for s in sents if not s.skip]
    assert read == [
        ("", "The marmalade lighthouse is where this test starts.", "text"),
        ("", "What you need", "heading"),
        ("First,", "Two eggs", "item"),
        ("Second,", "A cup of flour", "item"),
        ("Finally,", "Some milk", "item"),
        ("", "Steps", "heading"),
        ("1.", "Mix everything.", "item"),        # the author's numbers are read as numbers
        ("2.", "Cook it slowly.", "item"),
        ("", "Enjoy the result.", "text"),
    ]
    assert [s.text for s in sents if s.skip] == ["Share", "Subscribe to our newsletter"]
    for s in sents:  # bullets are outside the highlighted span
        assert CHROME_SAMPLE[s.start:s.end] == s.text


def test_cookie_banner_and_repeated_lines_skipped():
    raw = ("We use cookies to improve your experience. Accept or reject.\nReal text here.\n"
           "Posted by Ann\nMore real text.\nPosted by Ann\nPosted by Ann\nThe end.")
    kept = [s.text for s in split_sentences(raw) if not s.skip]
    assert kept == ["Real text here.", "More real text.", "The end."]


def test_pauses():
    from pointread.text import pause_after
    sents = split_sentences("Title\nOne. Two.\n• Item a\n• Item b\nLast.")
    texts = [s.text for s in sents]
    pauses = dict(zip(texts, (pause_after(sents, i) for i in range(len(sents)))))
    assert pauses["Title"] > pauses["Two."] > pauses["Item a"] > pauses["One."]


def test_list_items_in_french():
    sents = split_sentences("Il faut :\n- deux œufs et de la farine\n- un peu de lait pour la pâte")
    assert [s.prefix for s in sents if s.kind == "item"] == ["Premièrement,", "Deuxièmement,"]


def langs(raw):
    return [(s.text, s.lang) for s in split_sentences(raw)]


def test_proper_nouns_do_not_flip_language():
    assert guess_lang("Jean-Pierre Dubois went to the market in Paris on Monday.") == "en"
    assert guess_lang("Michael Johnson est arrivé hier soir à la maison avec Sarah.") == "fr"
    assert guess_lang("The Château de Versailles is near Paris, said François.") == "en"


def test_short_lines_inherit_document_language():
    raw = ("Introduction\nLe lendemain, elle est partie très tôt pour éviter la pluie. "
           "Personne ne l'a vue partir ce matin-là.\nMerci\nOK")
    assert {lang for _, lang in langs(raw)} == {"fr"}


def test_french_sentence_inside_english_paragraph():
    raw = ("She stopped at the door and turned around. Je ne sais pas du tout ce que tu veux dire. "
           "Then she left without another word.")
    assert [lang for _, lang in langs(raw)] == ["en", "fr", "en"]


def test_numbered_roman_heading_stays_whole():
    sents = split_sentences("History\nII. Decline\nAfter the war, things changed a lot.")
    assert [(s.text, s.kind) for s in sents] == [
        ("History", "heading"), ("II. Decline", "heading"), ("After the war, things changed a lot.", "text")]


def test_heading_takes_language_of_next_paragraph():
    raw = ("The tower is old and nobody visits it anymore these days.\nLe phare de la Marmelade\n"
           "Situé sur la côte nord de l'île, le phare a été construit au XIXe siècle.")
    assert [s.lang for s in split_sentences(raw)] == ["en", "fr", "fr"]


PDF_LIKE = (
    "The marmalade lighthouse stood at the edge of the harbour, where the keeper\n"
    "counted ships every evening and wrote their names in a small blue note-\n"
    "book that he kept in his coat. Nobody knew why he did it, and when Maria\n"
    "Haddad asked him one winter, he only smiled and kept writing.\n"
    "History\n"
    "The tower was built between 1847 and 1852 by a company from Glasgow that\n"
    "also built bridges.\n"
)


def test_soft_line_breaks_are_joined():
    sents = [s for s in split_sentences(PDF_LIKE)]
    texts = [" ".join(s.text.split()) for s in sents]
    assert texts == [
        "The marmalade lighthouse stood at the edge of the harbour, where the keeper counted ships every "
        "evening and wrote their names in a small blue note- book that he kept in his coat.",
        "Nobody knew why he did it, and when Maria Haddad asked him one winter, he only smiled and kept writing.",
        "History",
        "The tower was built between 1847 and 1852 by a company from Glasgow that also built bridges.",
    ]
    assert [s.kind for s in sents] == ["text", "text", "heading", "text"]
    # no pause inside the wrapped sentences: only the paragraph ends are block ends
    assert [s.block_end for s in sents] == [False, True, True, True]
    for s in sents:
        assert PDF_LIKE[s.start:s.end] == s.text


def test_hard_breaks_stay():
    raw = "Ingredients:\n• Two eggs\n• Some milk\n\nThe end of one paragraph\nNext Paragraph Title\nBody text here."
    blocks = [raw[a:b] for a, b in __import__("pointread.text", fromlist=["x"]).logical_blocks(raw)]
    assert blocks == ["Ingredients:", "• Two eggs", "• Some milk", "The end of one paragraph",
                      "Next Paragraph Title", "Body text here."]


CHAT = """Here is how to check the logs.
Copy
Fork from here
Pin as chapter
Read aloud
19 hours ago
Ran 2 commands
Created qwen_stress.py, ran a command
Show more
12s
More options for Project work resumed
The answer continues in this paragraph."""


def test_chat_app_interface_text_is_skipped():
    kept = [s.text for s in split_sentences(CHAT) if not s.skip]
    assert kept == ["Here is how to check the logs.", "The answer continues in this paragraph."]


MIXED = """Logs are written to a folder.
.venv\\Scripts\\python -m pointread --quit
%LOCALAPPDATA%\\PointRead\\logs
| Measure | Before | Now |
|---|---|---|
| App RAM | 2.3 GB | 97 MB |
def stop(self):
    self._sid += 1
The reader keeps going after all of that."""


def test_code_tables_and_commands_become_blocks_and_reading_goes_on():
    from pointread.text import line_kind
    sents = split_sentences(MIXED)
    kinds = [(s.kind, s.text.splitlines()[0][:20]) for s in sents]
    assert kinds == [("text", "Logs are written to "), ("code", ".venv\\Scripts\\python"),
                     ("table", "| Measure | Before |"), ("code", "def stop(self):"),
                     ("text", "The reader keeps goi")]
    assert line_kind("Import the data before you start.") == "text"       # prose that starts like code
    assert line_kind("for the next few minutes, wait.") == "text"
    assert line_kind("    x = compute(a, b)") == "code"
    for s in sents:
        assert MIXED[s.start:s.end] == s.text


PAGED = ("THE ELEMENTS OF STYLE\r\n12\r\nChapter 1\r\nThe keeper counted the ships every evening and wrote their names in a\r\n"
         "small blue notebook that he kept under the floor of the lighthouse.\r\n" + "Filler sentence that runs on. " * 12 +
         "\r\nShe said that the harbour was quiet that night, and the keeper\r\n13\r\nTHE ELEMENTS OF STYLE\r\n"
         "agreed with her before he went up the stairs.\r\n" + "More filler text goes here. " * 12 +
         "\r\n14\r\nTHE ELEMENTS OF STYLE\r\nChapter 2\r\nThe end of the book.")


def test_page_numbers_and_running_headers_are_skipped_and_sentences_rejoined():
    sents = [s for s in split_sentences(PAGED) if not s.skip]
    spoken = " ".join(s.text for s in sents)
    assert "ELEMENTS" not in spoken and not re.search(r"\b1[234]\b", spoken)
    joined = next(s for s in sents if s.text.startswith("She said"))
    assert re.sub(r"\s+", " ", joined.text) == ("She said that the harbour was quiet that night, and the keeper "
                                                 "agreed with her before he went up the stairs.")
    assert [s.text for s in sents if s.text.startswith("Chapter")] == ["Chapter 1", "Chapter 2"]
    for s in sents:                                  # offsets still point into the original text
        assert re.sub(r"\s+", " ", PAGED[s.start:s.end]).startswith(re.sub(r"\s+", " ", s.text)[:10])


def test_a_lone_number_in_ordinary_text_is_kept():
    raw = "Scores\r\nThe final score was close.\r\n42\r\nThat was the answer to everything."
    assert "42" in [s.text for s in split_sentences(raw)]


def test_a_wrapped_line_starting_with_a_dash_continues_the_sentence():
    raw = "Louella didn’t answer\r\r\n— not right away — and the wind kept on."
    sents = split_sentences(raw)
    assert len(sents) == 1 and sents[0].kind != "item"
