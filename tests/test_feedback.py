"""The Request button: text and a picture from paid people. The picture is re-drawn, never kept as sent."""
import base64
import io
import os
import time

import pytest
from helpers import *
from fakes import FakeNet
from PIL import Image
from app import config, feedback, plans, users, web

import importlib.util
spec = importlib.util.spec_from_file_location("requests_tool", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "requests_tool.py"))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "f.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT"])
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:o@example.com")
    monkeypatch.setattr(users, "_DUMMY_HASH", None)


def mk(email="a@x.com", plan=None):
    u = users.create_user(email, "password1", True)
    return users.set_plan(u["id"], plan) if plan else u


def pic(fmt="PNG", size=(40, 30), mode="RGB", color=(200, 10, 10), **save):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, fmt, **save)
    return buf.getvalue()


def b64(raw):
    return base64.b64encode(raw).decode()


def stored(sha):
    return open(feedback.image_path(sha), "rb").read()


# ---------------------------------------------------------------- who and what
def test_plans_decide_who_may_send():
    assert plans.PLANS["free"]["requests"] is False and plans.PLANS["basic"]["requests"] is True and plans.PLANS["max"]["requests"] is True
    with pytest.raises(ValueError, match="cannot send"):
        feedback.create(mk(plan="free"), "I want a Stochastic RSI alert", None, True)


def test_the_terms_must_be_accepted_exactly():
    u = mk()
    for bad in (False, None, "true", 1, "yes", [], 0):
        with pytest.raises(ValueError, match="Terms and Conditions"):
            feedback.create(u, "I want a Stochastic RSI alert", None, bad)
    assert feedback.count_for(u["id"]) == 0


@pytest.mark.parametrize("bad", [None, 5, "", "   ", "abcd", "x" * 2001, ["a"], b"bytes"])
def test_bad_text_is_refused(bad):
    with pytest.raises(ValueError):
        feedback.create(mk(), bad, None, True)


def test_text_is_kept_as_plain_text_without_control_characters():
    u = mk()
    rid = feedback.create(u, "  Hello\x00 there\x1b[31m\r\nsecond <script>alert(1)</script> line  ", None, True)
    r = feedback.get(rid)
    assert r["text"] == "Hello there[31m\nsecond <script>alert(1)</script> line"
    assert "\x00" not in r["text"] and "\x1b" not in r["text"] and "\r" not in r["text"]
    assert r["terms_version"] == config.TERMS_VERSION and r["status"] == "new" and r["email"] == "a@x.com" and r["image"] is None


@pytest.mark.parametrize("text,flag", [("please add RSI alerts", False), ("see https://evil.example/x", True), ("go to www.bad.xyz now", True),
                                       ("visit free-coins.com today", True), ("my idea: buy low sell high", False)])
def test_links_are_flagged_for_the_team(text, flag):
    assert feedback.get(feedback.create(mk(), text, None, True))["link"] is flag


# ---------------------------------------------------------------- the picture
@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP", "GIF"])
def test_normal_pictures_are_accepted_and_saved_as_a_fresh_png(fmt):
    sha = feedback.save_image(b64(pic(fmt)))
    out = stored(sha)
    assert out[:8] == b"\x89PNG\r\n\x1a\n" and Image.open(io.BytesIO(out)).size == (40, 30)
    assert os.path.basename(feedback.image_path(sha)) == sha + ".png"


def test_hidden_data_in_a_picture_is_gone():
    raw = pic("PNG") + b"<?php system($_GET['c']); ?>PK\x03\x04hidden zip"           # a file glued on the end
    out = stored(feedback.save_image(b64(raw)))
    assert b"<?php" not in out and b"PK\x03\x04" not in out
    exif_img = Image.new("RGB", (20, 20), (1, 2, 3))
    ex = Image.Exif()
    ex[0x010E] = "SECRET-DESCRIPTION"
    buf = io.BytesIO()
    exif_img.save(buf, "JPEG", exif=ex)
    assert b"SECRET-DESCRIPTION" in buf.getvalue()
    out = stored(feedback.save_image(b64(buf.getvalue())))
    assert b"SECRET-DESCRIPTION" not in out and b"Exif" not in out
    png_text = io.BytesIO()
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo(); info.add_text("Comment", "EMBEDDED-NOTE")
    Image.new("RGB", (10, 10)).save(png_text, "PNG", pnginfo=info)
    assert b"EMBEDDED-NOTE" in png_text.getvalue()
    assert b"EMBEDDED-NOTE" not in stored(feedback.save_image(b64(png_text.getvalue())))


def test_the_name_on_disk_is_made_here_from_the_picture_only():
    a = feedback.save_image(b64(pic("PNG")))
    b = feedback.save_image(b64(pic("PNG")))
    c = feedback.save_image(b64(pic("PNG", color=(1, 2, 3))))
    assert a == b != c and len(a) == 64
    assert sorted(os.listdir(os.path.join(config.DATA_DIR, "requests"))) == sorted([a + ".png", c + ".png"])
    assert feedback.image_path("../../etc/passwd") is None and feedback.image_path("A" * 64) is None and feedback.image_path(None) is None


def test_transparency_is_kept_and_big_pictures_are_made_smaller():
    out = Image.open(io.BytesIO(stored(feedback.save_image(b64(pic("PNG", mode="RGBA", color=(1, 2, 3, 0)))))))
    assert out.mode == "RGBA" and out.getpixel((0, 0))[3] == 0
    big = Image.open(io.BytesIO(stored(feedback.save_image(b64(pic("PNG", size=(3000, 1000)))))))
    assert max(big.size) == 2000 and big.size == (2000, 667)


@pytest.mark.parametrize("raw", [
    b"", b"just some text pretending to be a picture", b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
    b"%PDF-1.4 fake", b"MZ\x90\x00 fake exe", b"GIF89a" + b"\x00" * 3, b"\x89PNG\r\n\x1a\n" + b"junk",
])
def test_things_that_are_not_pictures_are_refused(raw):
    with pytest.raises(ValueError):
        feedback.save_image(b64(raw))


def test_a_cut_off_picture_is_refused():
    with pytest.raises(ValueError, match="could not be read"):
        feedback.save_image(b64(pic("PNG", size=(300, 300))[:200]))


def test_a_picture_with_too_many_pixels_is_refused():
    with pytest.raises(ValueError, match="too big"):
        feedback.save_image(b64(pic("PNG", size=(6000, 6000))))


def test_a_picture_of_the_wrong_type_is_refused_even_if_it_is_a_real_picture():
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "BMP")
    with pytest.raises(ValueError, match="PNG, JPG"):
        feedback.save_image(b64(buf.getvalue()))
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "TIFF")
    with pytest.raises(ValueError):
        feedback.save_image(b64(buf.getvalue()))


@pytest.mark.parametrize("bad", [None, 5, ["x"], "not base64 !!", "abc", "%%%%", "A" * 5_000_000])
def test_bad_encoding_or_size_is_refused(bad):
    with pytest.raises(ValueError):
        feedback.save_image(bad)


def test_too_many_bytes_are_refused():
    noise = os.urandom(3 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match="3 MB"):
        feedback.save_image(b64(noise))


def test_a_refused_picture_leaves_no_file_and_no_request():
    u = mk()
    with pytest.raises(ValueError):
        feedback.create(u, "please look at this", b64(b"not a picture"), True)
    assert feedback.count_for(u["id"]) == 0
    assert not os.path.exists(os.path.join(config.DATA_DIR, "requests")) or os.listdir(os.path.join(config.DATA_DIR, "requests")) == []


# ---------------------------------------------------------------- over the web
class FR:
    status = {}

    def bootstrap_all(self):
        pass


def client(email="w@x.com", plan="max"):
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert cl.post("/api/signup", json={"email": email, "password": "password1", "accept": True}).status_code == 200
    users.set_plan(users.user_by_email(email)["id"], plan)
    return cl


def test_web_send_with_a_picture():
    cl = client()
    r = cl.post("/api/request", json={"text": "I want a Stochastic RSI alert", "image": b64(pic("JPEG")), "terms": True})
    assert r.status_code == 200 and r.get_json()["ok"] is True
    row = feedback.get(r.get_json()["id"])
    assert row["text"] == "I want a Stochastic RSI alert" and feedback.image_path(row["image"])
    r = cl.post("/api/request", json={"text": "no picture this time", "terms": True})
    assert r.status_code == 200 and feedback.get(r.get_json()["id"])["image"] is None


def test_web_refusals():
    cl = client()
    ok = {"text": "I want a Stochastic RSI alert", "terms": True}
    assert cl.post("/api/request", json=dict(ok, terms=False)).status_code == 400
    assert cl.post("/api/request", json={"text": "I want it"}).status_code == 400
    assert cl.post("/api/request", json=dict(ok, image="zzz")).status_code == 400
    assert cl.post("/api/request", json=dict(ok, text="")).status_code == 400
    assert cl.post("/api/request", data="text=hello", content_type="application/x-www-form-urlencoded").status_code == 415
    assert cl.get("/api/request").status_code == 405
    assert feedback.count_for(users.user_by_email("w@x.com")["id"]) == 0
    assert feedback.rows() == []


def test_web_free_is_refused_and_me_says_so():
    cl = client(plan="free")
    assert cl.post("/api/request", json={"text": "I want a Stochastic RSI alert", "terms": True}).status_code == 403
    assert cl.get("/api/me").get_json()["plan"]["requests"] is False
    assert client("m@x.com", "max").get("/api/me").get_json()["plan"]["requests"] is True


def test_web_needs_login_and_the_notice():
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert cl.post("/api/request", json={}).status_code == 401
    cl = client()
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert cl.post("/api/request", json={"text": "I want a Stochastic RSI alert", "terms": True}).status_code == 403


def test_web_slowed_down():
    cl = client()
    codes = [cl.post("/api/request", json={"text": f"request number {k}", "terms": True}).status_code for k in range(12)]
    assert codes[:10] == [200] * 10 and codes[10:] == [429, 429]


def test_only_the_request_route_takes_a_big_body():
    cl = client()
    big = "A" * (4 * 1024 * 1024)
    assert cl.post("/api/request", json={"text": "hello there", "image": big, "terms": True}).status_code == 400    # reached our own checks
    assert cl.post("/api/request", json={"text": "hello there", "image": "A" * (6 * 1024 * 1024), "terms": True}).status_code == 413
    assert cl.post("/api/prefs", json={"pairs": ["BTCUSDT"], "pad": "A" * 40000}).status_code == 413              # everything else: 32 KB
    assert cl.post("/api/live", json={"symbol": "BTCUSDT", "pad": "A" * 40000}).status_code == 413


def test_nobody_can_fetch_a_picture_over_the_web():
    cl = client()
    rid = cl.post("/api/request", json={"text": "I want a Stochastic RSI alert", "image": b64(pic()), "terms": True}).get_json()["id"]
    sha = feedback.get(rid)["image"]
    for path in (f"/requests/{sha}.png", f"/data/requests/{sha}.png", f"/{sha}.png", f"/api/request/{sha}", f"/icons/{sha}.png", f"/icons/../{sha}.png"):
        assert cl.get(path).status_code in (404, 405), path


def test_deleting_the_account_removes_the_requests_and_their_pictures():
    cl = client("a@x.com")
    other = client("b@x.com")
    same = b64(pic("PNG", color=(5, 5, 5)))
    a1 = cl.post("/api/request", json={"text": "my own picture request", "image": b64(pic()), "terms": True}).get_json()["id"]
    a2 = cl.post("/api/request", json={"text": "a picture both of us sent", "image": same, "terms": True}).get_json()["id"]
    other.post("/api/request", json={"text": "the same picture from b", "image": same, "terms": True})
    own, both = feedback.get(a1)["image"], feedback.get(a2)["image"]
    assert cl.post("/api/account/delete", json={"password": "wrong"}).status_code == 400
    assert feedback.get(a1) is not None and feedback.image_path(own)                       # a wrong password changed nothing
    assert cl.post("/api/account/delete", json={"password": "password1"}).status_code == 200
    assert feedback.get(a1) is None and feedback.get(a2) is None
    assert feedback.image_path(own) is None                                                 # only a's picture is gone
    assert feedback.image_path(both) is not None                                            # b still has the same picture


def test_the_notice_version_changed_with_the_new_line():
    assert config.ACK_VERSION == "2"


# ---------------------------------------------------------------- the team's tool
def test_the_team_tool_lists_shows_exports_and_marks(tmp_path):
    u = mk()
    r1 = feedback.create(u, "Please add a Stochastic RSI alert\nwith 14 and 3", b64(pic()), True)
    r2 = feedback.create(u, "look at https://evil.example now please", None, True)
    lines = []
    out = lines.append
    assert tool.main(["t", "list"], out) == 0
    assert len(lines) == 2 and "PIC" in lines[0] and "LINK" not in lines[0] and "LINK" in lines[1] and "a@x.com" in lines[0]
    lines.clear()
    tool.main(["t", "show", str(r1)], out)
    assert "Stochastic RSI" in lines[0] and "has a picture" in lines[0] and "terms v1" in lines[0]
    lines.clear()
    assert tool.main(["t", "export", str(r1), str(tmp_path / "out")], out) == 0
    assert open(tmp_path / "out" / f"request_{r1}.txt", encoding="utf-8").read().count("Stochastic RSI") == 1
    assert open(tmp_path / "out" / f"request_{r1}.png", "rb").read()[:4] == b"\x89PNG"
    assert tool.main(["t", "done", str(r2)], out) == 0 and feedback.get(r2)["status"] == "done"
    lines.clear()
    tool.main(["t", "list", "new"], out)
    assert len(lines) == 1
    assert tool.main(["t", "show", "999"], out) == 1 and tool.main(["t", "show", "abc"], out) == 2 and tool.main(["t"], out) == 2


def test_the_page_has_the_request_form_and_the_terms():
    js = open(os.path.join(web.STATIC_DIR, "app.js"), encoding="utf-8").read()
    assert "'/api/request'" in js and "data-form=\"request\"" in js and "terms.c11" in js and "nav.request" in js
    en = __import__("json").load(open(os.path.join(web.STATIC_DIR, "i18n", "en.json"), encoding="utf-8"))
    assert len([k for k in en if k.startswith("terms.c")]) == 11
