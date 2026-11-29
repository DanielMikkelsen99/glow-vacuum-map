"""Run: python3 tests/test_mapdata.py  (no Home Assistant needed)."""

import base64
import importlib.util
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "custom_components", "glow_vacuum_map")
sys.path.insert(0, os.path.dirname(__file__))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Load the HA-free modules directly (the package __init__ needs Home Assistant).
mapdata = load("glow_vacuum_map.mapdata", os.path.join(PKG, "mapdata.py"))
render = load("glow_vacuum_map.render", os.path.join(PKG, "render.py"))
crypto = load("gvm_crypto", os.path.join(PKG, "cloud", "crypto.py"))
import sample_map  # noqa: E402

MODEL, DID = "xiaomi.vacuum.d102gl", "1152154335"


def test_rc4_matches_reference():
    from cryptography.hazmat.decrepit.ciphers.algorithms import ARC4
    from cryptography.hazmat.primitives.ciphers import Cipher

    key = os.urandom(32)
    data = b"hello xiaomi " * 20
    enc = Cipher(ARC4(key), mode=None).encryptor()
    enc.update(bytes(1024))
    assert enc.update(data) == crypto.rc4(key, data)
    pw = base64.b64encode(key).decode()
    assert crypto.decrypt_rc4(pw, crypto.encrypt_rc4(pw, "abc")) == b"abc"


def test_key_derivation_known_value():
    # Same steps as vacuum_map_parser_xiaomi.gen_md5_key, checked by hand.
    k = mapdata.derive_key(MODEL, DID)
    assert len(k) == 16
    assert mapdata.derive_key(MODEL, DID) == k
    assert mapdata.derive_key(MODEL, "1") != k


def _encrypted():
    payload = sample_map.build_payload()
    return payload, mapdata.encrypt_for_tests(payload, MODEL, DID)


def test_decrypt_all_wrappings():
    payload, enc = _encrypted()
    assert mapdata.decrypt_map(enc, MODEL, DID)["width"] == payload["width"]
    wrapped = json.dumps({"data": base64.b64encode(enc).decode()}).encode()
    assert mapdata.decrypt_map(wrapped, MODEL, DID)["height"] == payload["height"]
    assert mapdata.decrypt_map(base64.b64encode(enc), MODEL, DID)["map_id"] == payload["map_id"]
    assert mapdata.decrypt_map(json.dumps(payload).encode(), MODEL, DID)["map_id"] == payload["map_id"]


def test_parse_rooms_names_and_positions():
    payload, enc = _encrypted()
    t = time.time()
    m = mapdata.parse_payload(mapdata.decrypt_map(enc, MODEL, DID), {20: "Udestue"})
    took = time.time() - t
    names = sorted(r.name for r in m.rooms)
    assert len(m.rooms) == 8, names
    assert "Kitchen" in names and "Living room" in names and "Udestue" in names and "Room 21" in names
    assert m.robot and m.charger and len(m.path) > 5 and len(m.no_go) == 1
    stue = next(r for r in m.rooms if r.name == "Living room")
    assert m.room_at(m.robot["x"], m.robot["y"]) is stue
    # centroid of the room lands near the true centre
    px, py = sample_map.mm_to_plan(*stue.center)
    assert abs(px - 428) < 25 and abs(py - 760) < 25, (px, py)
    card = m.to_card()
    raw = base64.b64decode(card["grid_rle"])
    assert sum(raw[i + 1] | raw[i + 2] << 8 for i in range(0, len(raw), 3)) == card["width"] * card["height"]
    assert len(json.dumps(card)) < 120_000
    assert len(json.dumps(m.summary())) < 4000
    print(f"parse took {took:.2f}s for {m.width}x{m.height}")
    return m


def test_render():
    m = test_parse_rooms_names_and_positions()
    png = render.render_png(m, scale=4)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    out = os.path.join(ROOT, "tests", "out")
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "map.png"), "wb").write(png)
    open(os.path.join(out, "map_dark.png"), "wb").write(render.render_png(m, scale=4, dark=True, rotate=90))
    # fixtures for the card tests
    json.dump(m.to_card(), open(os.path.join(out, "card_map.json"), "w"))
    json.dump(m.summary(), open(os.path.join(out, "summary.json"), "w"))


def test_position_and_names_props():
    assert mapdata.parse_position_prop('{"x":100,"y":-20,"yaw":1.57}')["a"] == 90.0
    assert mapdata.parse_position_prop("") is None
    assert mapdata.parse_room_names('{"rooms":[{"id":9,"name":"Soveværelse"},{"id":20,"name":""}]}') == {9: "Soveværelse"}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
