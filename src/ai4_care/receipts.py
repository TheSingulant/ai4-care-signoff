"""Caregiver sign-off binding and signed receipts (ai4-care-binding/1, ai4-care-receipt/1).

The binding ties a caregiver's sign-off to the exact source documents (by
SHA-256), what Gemini read from them, the draft schedule, the flags, and the
caregiver's review decisions. The receipt carries that binding and is signed
with Ed25519 over canonical JSON.
"""
from __future__ import annotations

import copy
import datetime as _dt
import os
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from ai4_care.canonical import canonical_bytes, sha256_hex
from ai4_care.keys import key_id, public_hex, sign_b64

BINDING_VERSION = "ai4-care-binding/1"
RECEIPT_VERSION = "ai4-care-receipt/1"
DECISIONS = ("confirmed_as_written", "asked_pharmacist", "excluded")
DECISION_LABEL = {
    "confirmed_as_written": "Confirmed as written in the document",
    "asked_pharmacist": "Asked the pharmacist",
    "excluded": "Left out of the schedule",
}


def rfc3339(ts: float) -> str:
    return _dt.datetime.fromtimestamp(int(ts), tz=_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def digest(value: Any) -> str:
    return sha256_hex(canonical_bytes(value))


def document_manifest(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{
        "doc_id": d["doc_id"],
        "filename": d["filename"],
        "kind": d["kind"],
        "sha256": d["sha256"],
        "bytes": d["bytes"],
    } for d in documents]


def extraction_snapshot(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{
        "doc_id": d["doc_id"],
        "sha256": d["sha256"],
        "document_kind": d["reading"]["document_kind"],
        "medications": d["reading"]["medications"],
    } for d in documents]


def build_binding(*, documents: list[dict[str, Any]], flags: list[dict[str, Any]], schedule: dict[str, Any],
                  decisions: dict[str, str], caregiver_label: str, model: str) -> dict[str, Any]:
    manifest = document_manifest(documents)
    snapshot = extraction_snapshot(documents)
    ordered = [{"flag_id": k, "decision": decisions[k]} for k in sorted(decisions, key=lambda x: (len(x), x))]
    binding = {
        "binding_version": BINDING_VERSION,
        "documents": manifest,
        "documents_sha256": digest(manifest),
        "extraction_sha256": digest(snapshot),
        "flags_sha256": digest(flags),
        "schedule_sha256": digest(schedule),
        "decisions": ordered,
        "decisions_sha256": digest(ordered),
        "caregiver_label": caregiver_label,
        "extraction_model": model,
    }
    binding["binding_sha256"] = digest(binding)
    return binding


class CareReceiptSigner:
    def __init__(self, private_key: Ed25519PrivateKey, issuer: str = "ai4-care-signoff") -> None:
        self._key = private_key
        self.issuer = issuer
        self.public_key_hex = public_hex(private_key.public_key())
        self.key_id = key_id(private_key.public_key())

    def issue(self, *, binding: dict[str, Any], packet_label: str, signed_off_at: float,
              review_summary: dict[str, Any]) -> dict[str, Any]:
        receipt: dict[str, Any] = {
            "receipt_version": RECEIPT_VERSION,
            "receipt_id": os.urandom(16).hex(),
            "kind": "caregiver_signoff",
            "packet_label": packet_label,
            "signed_off_at": rfc3339(signed_off_at),
            "binding": copy.deepcopy(binding),
            "review_summary": copy.deepcopy(review_summary),
            "statement": ("A caregiver reviewed the flagged differences between the listed documents and signed off. "
                          "This receipt records what was reviewed. It is not medical advice."),
            "issuer": self.issuer,
            "signer_key_id": self.key_id,
            "signer_public_key": self.public_key_hex,
        }
        receipt["signature"] = sign_b64(self._key, canonical_bytes(receipt))
        return receipt


def _public_from_hex(value: str) -> Ed25519PublicKey:
    raw = bytes.fromhex(value)
    if len(raw) != 32:
        raise ValueError("public key must be 32 bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def verify_receipt(receipt: dict[str, Any], *, presented_documents: list[dict[str, Any]] | None = None,
                   trusted_key_hex: str | None = None) -> dict[str, Any]:
    """Check a receipt. presented_documents: [{filename, sha256}] of the documents on hand now."""
    import base64
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> bool:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    if not isinstance(receipt, dict) or receipt.get("receipt_version") != RECEIPT_VERSION:
        check("format", False, f"receipt_version must be {RECEIPT_VERSION}")
        return {"valid": False, "reason": "BAD_FORMAT", "checks": checks}
    check("format", True, RECEIPT_VERSION)

    body = {k: v for k, v in receipt.items() if k != "signature"}
    try:
        pub_hex = trusted_key_hex or receipt["signer_public_key"]
        pub = _public_from_hex(pub_hex)
        pub.verify(base64.b64decode(receipt["signature"], validate=True), canonical_bytes(body))
        sig_ok = True
    except (InvalidSignature, KeyError, ValueError, TypeError):
        sig_ok = False
    check("signature", sig_ok, "Ed25519 signature over the canonical receipt" +
          (" (pinned key)" if trusted_key_hex else " (embedded key)"))
    if trusted_key_hex and receipt.get("signer_public_key") != trusted_key_hex:
        check("signer", False, "receipt was signed by a different key than the pinned key")
        sig_ok = False
    try:
        kid_ok = key_id(_public_from_hex(receipt["signer_public_key"])) == receipt.get("signer_key_id")
    except (KeyError, ValueError, TypeError):
        kid_ok = False
    check("signer_key_id", kid_ok, "key id equals SHA-256 of the signer public key")

    binding = receipt.get("binding") or {}
    bind_ok = True
    if binding.get("binding_version") != BINDING_VERSION:
        bind_ok = False
    stated = binding.get("binding_sha256")
    recomputed = digest({k: v for k, v in binding.items() if k != "binding_sha256"}) if isinstance(binding, dict) else None
    bind_ok = bind_ok and stated == recomputed
    if bind_ok:
        bind_ok = binding.get("documents_sha256") == digest(binding.get("documents"))
        bind_ok = bind_ok and binding.get("decisions_sha256") == digest(binding.get("decisions"))
    check("binding", bind_ok, "binding digest and document/decision digests recompute")

    docs_ok = True
    changed: list[dict[str, Any]] = []
    if presented_documents is not None:
        signed = {d["filename"]: d["sha256"] for d in binding.get("documents", [])}
        now = {d["filename"]: d["sha256"] for d in presented_documents}
        for name, h in signed.items():
            if name not in now:
                changed.append({"filename": name, "status": "MISSING", "signed_sha256": h})
            elif now[name] != h:
                changed.append({"filename": name, "status": "CHANGED", "signed_sha256": h, "presented_sha256": now[name]})
        for name, h in now.items():
            if name not in signed:
                changed.append({"filename": name, "status": "ADDED", "presented_sha256": h})
        docs_ok = not changed
        check("source_documents", docs_ok,
              "every source document matches the hash signed at sign-off" if docs_ok
              else "SOURCE DOCUMENT CHANGED: " + ", ".join(f"{c['filename']} ({c['status'].lower()})" for c in changed))

    valid = sig_ok and kid_ok and bind_ok and docs_ok
    if not sig_ok:
        reason = "SIGNATURE_INVALID"
    elif not kid_ok or not bind_ok:
        reason = "RECEIPT_ALTERED"
    elif not docs_ok:
        reason = "SOURCE_DOCUMENT_CHANGED"
    else:
        reason = "VERIFIED"
    return {"valid": valid, "reason": reason, "checks": checks, "changed_documents": changed}
