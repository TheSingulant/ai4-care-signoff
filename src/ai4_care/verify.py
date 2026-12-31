"""Offline verifier for AI4 Care Sign-off receipts.

    python -m ai4_care.verify receipt.json --key <signer public key hex> [--documents DIR]

--documents hashes every file in DIR and checks it against the documents bound
at sign-off. Exit code 0 means verified.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from ai4_care.receipts import verify_receipt


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify an AI4 Care Sign-off receipt.")
    ap.add_argument("receipt")
    ap.add_argument("--key", help="pinned signer public key (hex). Without it the embedded key is used (inspection only).")
    ap.add_argument("--documents", help="directory of source documents to compare with the signed hashes")
    args = ap.parse_args(argv)
    receipt = json.loads(Path(args.receipt).read_text())
    presented = None
    if args.documents:
        presented = [{"filename": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                     for p in sorted(Path(args.documents).iterdir()) if p.is_file()]
    result = verify_receipt(receipt, presented_documents=presented, trusted_key_hex=args.key)
    for c in result["checks"]:
        print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['check']}: {c['detail']}")
    for c in result.get("changed_documents", []):
        print(f"      {c['filename']}: {c['status']}")
    print(("VERIFIED" if result["valid"] else "NOT VERIFIED") + f" ({result['reason']})")
    if not args.key:
        print("note: no --key given; the embedded key was used, which is inspection only.")
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
