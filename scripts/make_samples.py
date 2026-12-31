"""Generate the synthetic care packets (PDFs and label photos). All people, clinics and prescribers are fictional."""
from __future__ import annotations

import io
import json
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "samples"

SERIF = "/usr/share/fonts/truetype/sand-box/custom/Source Serif Pro/SourceSerifPro-Regular.ttf"
SERIF_B = "/usr/share/fonts/truetype/sand-box/custom/Source Serif Pro/SourceSerifPro-Semibold.ttf"
SANS = "/usr/share/fonts/truetype/sand-box/google/Inter/Inter-VariableFont_opsz,wght.ttf"

CLINIC = "HARBORVIEW COMMUNITY HOSPITAL (SYNTHETIC)"


def _pdf(path: Path, title: str, header_lines: list[str], sections: list[tuple[str, list[str]]]) -> None:
    c = canvas.Canvas(str(path), pagesize=letter, invariant=1)
    w, h = letter
    c.setFillColorRGB(0.42, 0.12, 0.12)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(54, h - 40, "SYNTHETIC SAMPLE - FICTIONAL PATIENT - NOT A REAL MEDICAL RECORD")
    c.setFillColorRGB(0.1, 0.1, 0.1)
    c.setFont("Times-Bold", 15)
    c.drawString(54, h - 66, CLINIC)
    c.setFont("Times-Bold", 13)
    c.drawString(54, h - 86, title)
    c.setLineWidth(0.6)
    c.line(54, h - 94, w - 54, h - 94)
    y = h - 114
    c.setFont("Times-Roman", 10.5)
    for line in header_lines:
        c.drawString(54, y, line)
        y -= 15
    y -= 8
    for heading, lines in sections:
        c.setFont("Times-Bold", 11.5)
        c.drawString(54, y, heading)
        y -= 16
        c.setFont("Times-Roman", 10.5)
        for line in lines:
            c.drawString(66, y, line)
            y -= 15
        y -= 8
    c.setFont("Helvetica", 8)
    c.setFillColorRGB(0.42, 0.12, 0.12)
    c.drawString(54, 36, "SYNTHETIC SAMPLE generated for the AI4 Care Sign-off demo. Names, prescribers and clinics are invented.")
    c.showPage()
    c.save()


def _label(path: Path, *, pharmacy: str, rx: str, patient: str, drug_lines: list[str], directions: list[str],
           qty: str, prescriber: str, angle: float = 0.0) -> None:
    W, H = 900, 620
    img = Image.new("RGB", (W + 160, H + 160), (214, 206, 190))
    lab = Image.new("RGB", (W, H), (252, 250, 244))
    d = ImageDraw.Draw(lab)
    f_small = ImageFont.truetype(SANS, 20)
    f_med = ImageFont.truetype(SANS, 26)
    f_big = ImageFont.truetype(SANS, 40)
    f_dir = ImageFont.truetype(SANS, 30)
    d.rectangle([0, 0, W, 64], fill=(28, 42, 70))
    d.text((24, 18), pharmacy, font=f_med, fill=(250, 248, 242))
    d.text((W - 250, 20), rx, font=f_med, fill=(250, 248, 242))
    d.text((24, 84), patient, font=f_med, fill=(20, 20, 20))
    d.line([24, 124, W - 24, 124], fill=(60, 60, 60), width=2)
    y = 146
    for i, line in enumerate(drug_lines):
        d.text((24, y), line, font=f_big if i == 0 else f_med, fill=(10, 10, 10))
        y += 54 if i == 0 else 36
    y += 10
    d.rectangle([18, y - 6, W - 18, y + 44 * len(directions) + 10], outline=(30, 30, 30), width=2)
    for line in directions:
        d.text((32, y), line, font=f_dir, fill=(10, 10, 10))
        y += 44
    y += 30
    d.text((24, y), qty, font=f_med, fill=(20, 20, 20))
    d.text((24, y + 38), prescriber, font=f_med, fill=(20, 20, 20))
    d.text((24, H - 44), "SYNTHETIC LABEL - DEMO ONLY - NOT A REAL PRESCRIPTION", font=f_small, fill=(120, 30, 30))
    if angle:
        lab = lab.rotate(angle, expand=True, resample=Image.BICUBIC, fillcolor=(214, 206, 190))
    img.paste(lab, ((img.width - lab.width) // 2, (img.height - lab.height) // 2))
    # subtle paper noise and blur so it reads as a phone photo
    rnd = random.Random(path.name)
    px = img.load()
    for _ in range(9000):
        x, yy = rnd.randrange(img.width), rnd.randrange(img.height)
        r, g, b = px[x, yy]
        n = rnd.randint(-10, 10)
        px[x, yy] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))
    img = img.filter(ImageFilter.GaussianBlur(0.4))
    img.save(path, "JPEG", quality=88)


PACKETS = {
    "packet-a-agree": {
        "title": "Packet A: documents agree",
        "summary": "Discharge summary, two bottle labels and a home care plan that all say the same thing.",
        "patient": "Jordan Ellis (SYNTHETIC)",
    },
    "packet-b-duplicate": {
        "title": "Packet B: same medicine under two names",
        "summary": "The discharge summary lists lisinopril; a bottle label says Prinivil (a brand name for lisinopril) with different directions.",
        "patient": "Morgan Hale (SYNTHETIC)",
    },
    "packet-c-mismatch": {
        "title": "Packet C: dose mismatch and an unclear instruction",
        "summary": "The discharge summary and the bottle label disagree on the lisinopril dose, and one instruction only says 'take as directed'.",
        "patient": "Riley Chen (SYNTHETIC)",
    },
}


def build() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    # ---------- Packet A ----------
    a = OUT / "packet-a-agree"; a.mkdir(exist_ok=True)
    _pdf(a / "discharge-summary.pdf", "DISCHARGE SUMMARY",
         ["Patient: Jordan Ellis (SYNTHETIC)    DOB: 01/01/1950    Discharged: 12/28/2026",
          "Attending: Dr. Pat Sample (SYNTHETIC)    Reason: pneumonia, resolved"],
         [("Discharge medications",
           ["1. Amoxicillin 500 mg capsule. Take 1 capsule by mouth three times daily for 7 days.",
            "2. Atorvastatin 20 mg tablet. Take 1 tablet by mouth once daily at bedtime."]),
          ("Follow-up", ["See primary care in 2 weeks. Bring this summary and all medicine bottles."])])
    _label(a / "label-amoxicillin.jpg", pharmacy="CORNER OAK PHARMACY (SYNTHETIC)", rx="Rx 100234",
           patient="JORDAN ELLIS (SYNTHETIC)", drug_lines=["AMOXICILLIN 500 MG CAPSULES", "Generic for: Amoxil"],
           directions=["Take 1 capsule by mouth three", "times daily for 7 days."],
           qty="Qty: 21 capsules    Refills: 0", prescriber="Prescriber: Dr. Pat Sample", angle=-1.5)
    _label(a / "label-atorvastatin.jpg", pharmacy="CORNER OAK PHARMACY (SYNTHETIC)", rx="Rx 100235",
           patient="JORDAN ELLIS (SYNTHETIC)", drug_lines=["ATORVASTATIN 20 MG TABLETS", "Generic for: Lipitor"],
           directions=["Take 1 tablet by mouth once", "daily at bedtime."],
           qty="Qty: 30 tablets    Refills: 2", prescriber="Prescriber: Dr. Pat Sample", angle=1.2)
    _pdf(a / "home-care-plan.pdf", "HOME CARE PLAN",
         ["Patient: Jordan Ellis (SYNTHETIC)    Prepared by: Home care nurse (SYNTHETIC)"],
         [("Daily routine",
           ["Morning (8:00 AM): amoxicillin 500 mg, 1 capsule with breakfast.",
            "Afternoon (2:00 PM): amoxicillin 500 mg, 1 capsule.",
            "Evening (8:00 PM): amoxicillin 500 mg, 1 capsule with dinner.",
            "Bedtime (10:00 PM): atorvastatin 20 mg, 1 tablet."]),
          ("Notes", ["Keep all bottles with their labels. Questions about medicines go to the pharmacist."])])

    # ---------- Packet B ----------
    b = OUT / "packet-b-duplicate"; b.mkdir(exist_ok=True)
    _pdf(b / "discharge-summary.pdf", "DISCHARGE SUMMARY",
         ["Patient: Morgan Hale (SYNTHETIC)    DOB: 02/02/1952    Discharged: 12/29/2026",
          "Attending: Dr. Lee Example (SYNTHETIC)    Reason: blood pressure check after a fall"],
         [("Discharge medications",
           ["1. Lisinopril 10 mg tablet. Take 1 tablet by mouth once daily in the morning.",
            "2. Metformin 500 mg tablet. Take 1 tablet by mouth twice daily with meals."]),
          ("Follow-up", ["Blood pressure check with primary care in 1 week."])])
    _label(b / "label-prinivil.jpg", pharmacy="CORNER OAK PHARMACY (SYNTHETIC)", rx="Rx 200481",
           patient="MORGAN HALE (SYNTHETIC)", drug_lines=["PRINIVIL 10 MG TABLETS", "(Lisinopril)"],
           directions=["Take 1 tablet by mouth twice", "daily."],
           qty="Qty: 60 tablets    Refills: 1", prescriber="Prescriber: Dr. Lee Example", angle=1.8)
    _label(b / "label-metformin.jpg", pharmacy="CORNER OAK PHARMACY (SYNTHETIC)", rx="Rx 200482",
           patient="MORGAN HALE (SYNTHETIC)", drug_lines=["METFORMIN 500 MG TABLETS", "Generic for: Glucophage"],
           directions=["Take 1 tablet by mouth twice", "daily with meals."],
           qty="Qty: 60 tablets    Refills: 3", prescriber="Prescriber: Dr. Lee Example", angle=-1.0)
    _pdf(b / "home-care-plan.pdf", "HOME CARE PLAN",
         ["Patient: Morgan Hale (SYNTHETIC)    Prepared by: Home care nurse (SYNTHETIC)"],
         [("Daily routine",
           ["Morning (8:00 AM): lisinopril 10 mg, 1 tablet.",
            "Morning (8:00 AM): metformin 500 mg, 1 tablet with breakfast.",
            "Evening (6:00 PM): metformin 500 mg, 1 tablet with dinner."]),
          ("Notes", ["Check that each bottle matches this plan before setting out pills."])])

    # ---------- Packet C ----------
    c = OUT / "packet-c-mismatch"; c.mkdir(exist_ok=True)
    _pdf(c / "discharge-summary.pdf", "DISCHARGE SUMMARY",
         ["Patient: Riley Chen (SYNTHETIC)    DOB: 03/03/1948    Discharged: 12/30/2026",
          "Attending: Dr. Sam Placeholder (SYNTHETIC)    Reason: heart failure follow-up"],
         [("Discharge medications",
           ["1. Lisinopril 10 mg tablet. Take 1 tablet by mouth once daily in the morning.",
            "2. Furosemide 20 mg tablet. Take 1 tablet by mouth once daily in the morning.",
            "3. Metoprolol succinate 25 mg tablet. Take as directed."]),
          ("Follow-up", ["Cardiology visit in 10 days. Bring all medicine bottles."])])
    _label(c / "label-lisinopril.jpg", pharmacy="CORNER OAK PHARMACY (SYNTHETIC)", rx="Rx 300917",
           patient="RILEY CHEN (SYNTHETIC)", drug_lines=["LISINOPRIL 20 MG TABLETS", "Generic for: Zestril"],
           directions=["Take 1 tablet by mouth once", "daily in the morning."],
           qty="Qty: 30 tablets    Refills: 2", prescriber="Prescriber: Dr. Sam Placeholder", angle=-2.0)
    _label(c / "label-furosemide.jpg", pharmacy="CORNER OAK PHARMACY (SYNTHETIC)", rx="Rx 300918",
           patient="RILEY CHEN (SYNTHETIC)", drug_lines=["FUROSEMIDE 20 MG TABLETS", "Generic for: Lasix"],
           directions=["Take 1 tablet by mouth once", "daily in the morning."],
           qty="Qty: 30 tablets    Refills: 1", prescriber="Prescriber: Dr. Sam Placeholder", angle=1.0)
    _label(c / "label-metoprolol.jpg", pharmacy="CORNER OAK PHARMACY (SYNTHETIC)", rx="Rx 300919",
           patient="RILEY CHEN (SYNTHETIC)", drug_lines=["METOPROLOL SUCCINATE 25 MG", "Extended-release tablets"],
           directions=["Take as directed."],
           qty="Qty: 30 tablets    Refills: 1", prescriber="Prescriber: Dr. Sam Placeholder", angle=0.8)
    _pdf(c / "home-care-plan.pdf", "HOME CARE PLAN",
         ["Patient: Riley Chen (SYNTHETIC)    Prepared by: Home care nurse (SYNTHETIC)"],
         [("Daily routine",
           ["Morning (8:00 AM): lisinopril, 1 tablet.",
            "Morning (8:00 AM): furosemide 20 mg, 1 tablet.",
            "Metoprolol succinate 25 mg: as directed."]),
          ("Notes", ["Weigh daily and write it down for the cardiology visit."])])

    manifest = {}
    for pid, meta in PACKETS.items():
        files = sorted(p.name for p in (OUT / pid).iterdir())
        manifest[pid] = {**meta, "files": [
            {"name": f, "kind": ("discharge_summary" if f.startswith("discharge") else
                                 "home_care_plan" if f.startswith("home") else "medicine_label")}
            for f in files]}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    build()
    print("samples written to", OUT)
