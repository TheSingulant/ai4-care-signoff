# AI⁴ Care Sign-off

![AI⁴ Care Sign-off: Gemini reads the documents, plain checks flag disagreements, a caregiver signs off, and the receipt fails if a document is swapped](docs/hero.png)

**Gemini reads discharge papers and medicine labels, plain checks flag where the documents disagree, and a caregiver signs off with a signed receipt.**

Live demo: https://care.thesingulant.ai · Built by **The Singulant / AI⁴** for the Gemini API New Year Virtual Hackathon (Cerebral Valley + Google DeepMind, Dec 31, 2026 – Jan 10, 2027).

> **Demo with synthetic data only. Not medical advice.** AI⁴ Care Sign-off organizes what documents say and where they disagree. It never says what anyone should take, change or stop. Ask a pharmacist or clinician before changing any medicine.

## The problem

A family caregiver often comes home from the hospital with a discharge summary, a handful of pill bottles and a home care plan. The papers can disagree: the same medicine listed under a brand name and a generic name with different directions, a discharge dose that does not match the bottle, or an instruction that only says "take as directed". The caregiver is usually not medically trained and has to work out what to ask.

## What it does

1. **Pick a synthetic packet** (or upload synthetic PDFs and photos).
2. **Gemini reads each document** (`gemini-helium`, structured output through the official Google GenAI SDK). For every medicine line it returns the name, strength, dose, frequency, timing and directions *as written*, a verbatim source quote, the page, and a read confidence.
3. **Plain code compares the documents.** Deterministic checks, with no model involved, flag:
   - the same medicine under a brand and a generic name with different directions,
   - different strengths, amounts per intake, frequencies or times of day across documents,
   - unclear instructions ("as directed", "as needed" / PRN),
   - lines Gemini marked as not clearly read,
   - a bottle label medicine missing from the discharge summary, or a discharge medicine with no label.
4. **A draft daily schedule** is built only from what the documents say. Medicines with a flag are held for review, not placed.
5. **Gemini explains each flag** in plain language, citing the source quotes, and drafts neutral **questions for the pharmacist**. The prompt forbids advice, and a post-filter marks any sentence that reads like a recommendation.
6. **The caregiver reviews every flag**: confirmed as written in the document, asked the pharmacist, or left out of the schedule. Sign-off is blocked until every flag has a decision.
7. **AI⁴ issues a signed receipt** (`ai4-care-receipt/1`). The sign-off is bound (`ai4-care-binding/1`) to the SHA-256 of every source document, what Gemini read, the flags, the schedule and the review decisions, and signed with Ed25519.
8. **Verify.** The receipt page, the public `/verify` page, or the offline CLI checks the signature and binding. If a source document is swapped or edited after sign-off, verification fails with **SOURCE DOCUMENT CHANGED**. The demo has a "Swap one bottle label, then verify" button.

## Voice read-back (Gemini Live, stretch)

After the flags appear, **Start voice** opens a Gemini Live session (`gemini-live-1`). **Read the schedule and flags** has Gemini Live read the draft schedule, what is held for review, and the pharmacist questions aloud. The caregiver can also **hold to talk** or type a question about what the documents say.

- The server mints a one-use **ephemeral token** (`POST /api/packets/{id}/live-token`) and the browser connects straight to the Live API with it. The API key never reaches the browser.
- The token is locked to the Live model, to audio replies, and to a system instruction that forbids medical advice and forbids signing off. The browser cannot change those rules.
- Voice cannot record a review decision or sign off. Sign-off stays a deliberate on-screen action.
- Each spoken reply is shown as a transcript. Audio is not stored. Voice tokens have their own hourly per-network cap.

## Try it

Open https://care.thesingulant.ai, choose **Packet C** (dose mismatch and an unclear instruction), review both flags, sign off, then press **Verify** and **Swap one bottle label, then verify**.

## Run locally

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export GOOGLE_API_KEY=...          # Gemini API key, kept server-side only
PYTHONPATH=src uvicorn ai4_care.app:app --port 8095
```

Open http://127.0.0.1:8095. Regenerate the synthetic samples with `python scripts/make_samples.py`.

Offline verifier:

```bash
PYTHONPATH=src python -m ai4_care.verify receipt.json --key <signer public key hex> --documents <folder of source documents>
```

The signing public key is shown on the `/verify` page and at `/api/info`.

Tests (offline, using recorded Gemini readings of the synthetic packets):

```bash
pip install pytest httpx && PYTHONPATH=src pytest -q
```

## How Gemini is used at runtime

| Step | Gemini feature |
|---|---|
| Read each PDF and label photo into cited JSON | `gemini-helium` document/vision understanding + structured output (`response_schema`) |
| Explain flags and draft pharmacist questions | `gemini-helium` structured output, constrained to "what the documents say" |
| Read the schedule and flags aloud, answer spoken or typed questions (stretch) | Gemini Live API `gemini-live-1`, audio replies, ephemeral tokens minted server-side |

The Gemini API key stays on the server. Sample packets reuse an earlier live Gemini reading of the identical file to save quota; the UI labels reused reads. Uploaded files are always read live, processed in memory and not stored. Per-network and global daily caps limit Gemini usage.

## Safety and privacy

- Synthetic data only. Every sample is marked SYNTHETIC; people, clinics and prescribers are invented.
- No clinical advice: the app reports what documents say and where they differ, and sends questions to a pharmacist.
- Disclaimer banner on every page.
- Uploads are held in memory for the visitor's session only.

## Disclosure of reused code

`src/ai4_care/canonical.py` (canonical JSON) and `src/ai4_care/keys.py` (Ed25519 key handling and key ids) are copied from The Singulant's Apache-2.0 project [ai4-gate-documents](https://github.com/TheSingulant/ai4-gate-documents), with only a disclosure header added. The receipt signing pattern follows that project. Everything care-specific was built during the hackathon: the care-packet schemas, the Gemini extraction and explanation prompts, the deterministic care checks, the schedule builder, the caregiver review and sign-off flow, the `ai4-care-binding/1` and `ai4-care-receipt/1` formats, the UI, the synthetic samples and the deployment.

Other open-source packages: FastAPI, Uvicorn, Pydantic, google-genai, cryptography, pypdfium2, Pillow, ReportLab (sample generation).

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
