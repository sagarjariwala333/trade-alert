"""Language files: every word the app asks for exists, nothing is left unused, and any new language is complete and safe."""
import json
import os
import re

from app import config, i18n

STATIC = os.path.join(os.path.dirname(i18n.__file__), "static")
KEY = re.compile(r"""['"]([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)['"]""")
PLACE = re.compile(r"\{([a-z_]+)\}")
SERVER_ONLY = {"lang.name"}


def js():
    return open(os.path.join(STATIC, "app.js"), encoding="utf-8").read()


def en():
    return json.load(open(os.path.join(STATIC, "i18n", "en.json"), encoding="utf-8"))


def used_keys():
    keys = set(KEY.findall(js()))
    keys |= {"dir.up", "dir.down", "dir.sideways"}              # built as 'dir.' + word
    from app import chart
    keys |= {"chart.type." + t for t in chart.TYPES}            # built as 'chart.type.' + the type
    return keys


def test_every_key_the_app_uses_exists_in_english():
    missing = sorted(k for k in used_keys() if k not in en())
    assert missing == []


def test_no_dead_words_in_english():
    dead = sorted(k for k in en() if k not in used_keys() and not k.startswith("server.") and k not in SERVER_ONLY)
    assert dead == []


def test_server_words_are_used_by_the_server():
    here = os.path.dirname(i18n.__file__)
    src = "".join(open(os.path.join(here, f), encoding="utf-8").read() for f in ("notify.py", "web.py", "email_alerts.py"))
    assert '"server.email.page." + k' in src                              # the pages of the email links build their words from this start
    for k in (k for k in en() if k.startswith("server.") and not k.startswith("server.email.page.")):
        assert f'"{k}"' in src, k
    page = {k.split(".")[3] if k.count(".") == 4 else k.split(".")[3] for k in en() if k.startswith("server.email.page.")}
    assert page == {"confirm", "notme", "unsub", "bad", "back"}


def test_files_are_plain_text_with_no_markup():
    for code in i18n.available():
        d = json.load(open(os.path.join(STATIC, "i18n", code + ".json"), encoding="utf-8"))
        assert d and all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in d.items()), code
        assert not [k for k, v in d.items() if "<" in v or ">" in v], code


def test_every_language_has_valid_keys_and_the_same_placeholders():
    base = en()
    for code in i18n.available():
        d = json.load(open(os.path.join(STATIC, "i18n", code + ".json"), encoding="utf-8"))
        assert i18n.CODE_RE.match(code)
        assert "lang.name" in d, code
        for k, v in d.items():
            assert k in base, (code, k)
            assert sorted(PLACE.findall(v)) == sorted(PLACE.findall(base[k])), (code, k)


def test_english_words_that_must_match_the_server_text():
    assert en()["notice.short"] == config.NOTICE
    assert en()["server.signals_identified"] == "{n} Signal Identified" and en()["sig.count"] == "{n} Signal Identified"
    assert en()["locked.title"] == "Signal Identified"


def test_the_app_has_no_english_sentence_left_in_the_code():
    """Words shown to people must come from the language file. Catches a forgotten literal like say('Saved.')."""
    src = js()
    for call in re.findall(r"""\b(?:say|alert|confirm)\(\s*(['"])([^'"]{3,})\1""", src):
        raise AssertionError("literal sentence in app.js: " + call[1])
    assert "textContent = '" not in src.replace("textContent = ''", "")


def test_translation_function_fills_blanks_and_falls_back():
    assert i18n.t("en", "past.title", n=7) == "What happened after the last 7 times"
    assert i18n.t("xx", "past.title", n=7) == "What happened after the last 7 times"           # no such language -> English
    assert i18n.t("en", "does.not.exist") == "does.not.exist"
    assert i18n.load("../en") == {} and i18n.load("EN") == {} and i18n.load(None) == {}
    assert i18n.available()[0] == "en"
