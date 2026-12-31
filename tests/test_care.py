"""Offline tests. Gemini is replaced by recorded readings of the synthetic packets."""
from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai4_care import app as appmod  # noqa: E402
from ai4_care import extract  # noqa: E402
from ai4_care.canonical import CanonicalError, canonical_bytes  # noqa: E402
from ai4_care.checks import build_schedule, ingredient_key, run_checks  # noqa: E402
from ai4_care.explain import advice_hits  # noqa: E402
from ai4_care.keys import load_or_create  # noqa: E402
from ai4_care.receipts import CareReceiptSigner, build_binding, verify_receipt  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def fixture_docs(packet: str) -> list[dict]:
    return json.loads((FIX / f"{packet}.json").read_text())["documents"]


EXPECTED = {
    "packet-a-agree": [],
    "packet-b-duplicate": ["DUPLICATE_NAME_DIFFERENT_DIRECTIONS"],
    "packet-c-mismatch": ["STRENGTH_MISMATCH", "UNCLEAR_INSTRUCTION"],
}


@pytest.mark.parametrize("packet,codes", EXPECTED.items())
def test_checks_on_recorded_readings(packet, codes):
    flags = run_checks(fixture_docs(packet))
    assert [f["code"] for f in flags] == codes
    for f in flags:
        assert f["sources"], "every flag cites at least one source"
        for s in f["sources"]:
            assert s["quote"]


def test_packet_c_strength_flag_quotes_both_documents():
    flags = run_checks(fixture_docs("packet-c-mismatch"))
    kinds = {s["kind"] for s in flags[0]["sources"]}
    assert {"discharge_summary", "medicine_label"} <= kinds
    assert "10 mg" in flags[0]["detail"] and "20 mg" in flags[0]["detail"]


def test_schedule_holds_flagged_medicines():
    docs = fixture_docs("packet-c-mismatch")
    sched = build_schedule(docs, run_checks(docs))
    held = {h["medicine_key"] for h in sched["held_for_review"]}
    assert held == {"lisinopril", "metoprolol"}
    placed = {i["medicine_key"] for s in sched["slots"] for i in s["items"]}
    assert placed == {"furosemide"}


def test_brand_generic_mapping():
    assert ingredient_key({"name_as_written": "PRINIVIL", "generic_name_as_written": "Lisinopril"}) == "lisinopril"
    assert ingredient_key({"name_as_written": "METFORMIN 500 MG TABLETS", "generic_name_as_written": ""}) == "metformin"
    assert ingredient_key({"name_as_written": "Metoprolol succinate", "generic_name_as_written": ""}) == "metoprolol"


def test_canonical_rejects_floats():
    with pytest.raises(CanonicalError):
        canonical_bytes({"a": 1.5})
    assert canonical_bytes({"b": 1, "a": [True, None]}) == b'{"a":[true,null],"b":1}'


def _signed_receipt():
    docs = fixture_docs("packet-c-mismatch")
    for d in docs:
        data = (ROOT / "samples" / "packet-c-mismatch" / d["filename"]).read_bytes()
        d["sha256"] = hashlib.sha256(data).hexdigest()
        d["bytes"] = len(data)
    flags = run_checks(docs)
    sched = build_schedule(docs, flags)
    decisions = {f["flag_id"]: "asked_pharmacist" for f in flags}
    binding = build_binding(documents=docs, flags=flags, schedule=sched, decisions=decisions,
                            caregiver_label="Test", model="gemini-helium")
    signer = CareReceiptSigner(load_or_create(None))
    receipt = signer.issue(binding=binding, packet_label="C", signed_off_at=1798000000,
                           review_summary={"flags_total": len(flags)})
    presented = [{"filename": d["filename"], "sha256": d["sha256"]} for d in docs]
    return signer, receipt, presented


def test_receipt_verifies_and_detects_swap_and_tamper():
    signer, receipt, presented = _signed_receipt()
    ok = verify_receipt(receipt, presented_documents=presented, trusted_key_hex=signer.public_key_hex)
    assert ok["valid"] and ok["reason"] == "VERIFIED"

    swapped = copy.deepcopy(presented)
    swapped[3]["sha256"] = "0" * 64
    bad = verify_receipt(receipt, presented_documents=swapped, trusted_key_hex=signer.public_key_hex)
    assert not bad["valid"] and bad["reason"] == "SOURCE_DOCUMENT_CHANGED"
    assert bad["changed_documents"][0]["filename"] == swapped[3]["filename"]

    altered = copy.deepcopy(receipt)
    altered["binding"]["decisions"][0]["decision"] = "confirmed_as_written"
    bad = verify_receipt(altered, presented_documents=presented, trusted_key_hex=signer.public_key_hex)
    assert not bad["valid"] and bad["reason"] == "SIGNATURE_INVALID"

    other = CareReceiptSigner(load_or_create(None))
    bad = verify_receipt(receipt, presented_documents=presented, trusted_key_hex=other.public_key_hex)
    assert not bad["valid"]


def test_missing_document_fails():
    signer, receipt, presented = _signed_receipt()
    res = verify_receipt(receipt, presented_documents=presented[1:], trusted_key_hex=signer.public_key_hex)
    assert res["reason"] == "SOURCE_DOCUMENT_CHANGED"
    assert res["changed_documents"][0]["status"] == "MISSING"


def test_advice_filter():
    assert advice_hits("You should take the 20 mg tablet.")
    assert not advice_hits("Which strength matches the current prescription?")


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    by_name = {}
    for packet in EXPECTED:
        for d in fixture_docs(packet):
            by_name[(packet, d["filename"])] = d["reading"]

    def fake_read(data, mime, **kw):
        h = hashlib.sha256(data).hexdigest()
        for packet in EXPECTED:
            for p in (ROOT / "samples" / packet).iterdir():
                if hashlib.sha256(p.read_bytes()).hexdigest() == h:
                    return {"reading": copy.deepcopy(by_name[(packet, p.name)]), "model": "gemini-helium",
                            "elapsed_ms": 1, "prompt_tokens": 0, "output_tokens": 0}
        # uploaded copy: fall back to the packet C lisinopril label reading
        return {"reading": copy.deepcopy(by_name[("packet-c-mismatch", "label-lisinopril.jpg")]), "model": "gemini-helium",
                "elapsed_ms": 1, "prompt_tokens": 0, "output_tokens": 0}

    monkeypatch.setattr(extract, "read_document", fake_read)
    monkeypatch.setattr(appmod.explain, "explain_flags", lambda flags, **kw: {
        "overview": "test", "explanations": [], "general_questions": [], "advice_filter": []})
    monkeypatch.setattr(appmod, "CACHE_DIR", str(tmp_path))
    appmod._read_cache.clear()
    c = TestClient(appmod.app, base_url="https://testserver")
    return c


def test_end_to_end_sample_signoff_and_swap(client):
    r = client.post("/api/packets/sample", json={"sample_id": "packet-c-mismatch"})
    assert r.status_code == 200, r.text
    p = r.json()
    pid = p["packet_id"]
    assert [f["code"] for f in p["flags"]] == ["STRENGTH_MISMATCH", "UNCLEAR_INSTRUCTION"]
    assert client.post(f"/api/packets/{pid}/signoff", json={}).status_code == 409
    for f in p["flags"]:
        assert client.post(f"/api/packets/{pid}/review", json={"flag_id": f["flag_id"], "decision": "asked_pharmacist"}).status_code == 200
    receipt = client.post(f"/api/packets/{pid}/signoff", json={"caregiver_label": "Tester"}).json()["receipt"]
    assert client.post(f"/api/packets/{pid}/verify", json={}).json()["valid"] is True
    swap = client.post(f"/api/packets/{pid}/verify", json={"swap": True}).json()
    assert swap["valid"] is False and swap["reason"] == "SOURCE_DOCUMENT_CHANGED"
    assert swap["changed_documents"][0]["filename"] == "label-lisinopril.jpg"
    assert client.post("/api/verify", json={"receipt": receipt}).json()["valid"] is True
    img = client.get(f"/api/packets/{pid}/docs/D1/page/1.png")
    assert img.status_code == 200 and img.content.startswith(b"\x89PNG")
    # a second visitor cannot see this packet
    from fastapi.testclient import TestClient
    other = TestClient(appmod.app, base_url="https://testserver")
    assert other.get(f"/api/packets/{pid}").status_code == 404


def test_upload_rejects_non_documents(client):
    r = client.post("/api/packets/upload", files=[("files", ("x.txt", b"hello world", "text/plain"))])
    assert r.status_code == 415


def test_pages_render(client):
    assert client.get("/").status_code == 200
    assert client.get("/verify").status_code == 200
    assert client.get("/healthz").json()["ok"] is True
    assert "Mubasher" not in client.get("/").text
