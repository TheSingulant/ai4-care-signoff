"""README hero: warm-paper Swiss editorial banner with real screenshots of the app."""
import sys, glob
from PIL import Image, ImageDraw, ImageFont

SC, OUT = sys.argv[1], sys.argv[2]
PAPER, INK, INK2, INK3, RULE, FLAG = "#F6F3EC", "#1C1B18", "#4A4842", "#7A776E", "#CFC9BB", "#6E1F1F"

def find(pats):
    for p in pats:
        g = glob.glob(p, recursive=True)
        if g:
            return g[0]
serif = find(["/usr/share/fonts/**/Newsreader-Variable*.ttf", "/usr/share/fonts/**/LiberationSerif-Regular.ttf"])
serif_i = find(["/usr/share/fonts/**/Newsreader-Italic-Variable*.ttf", "/usr/share/fonts/**/LiberationSerif-Italic.ttf"])
sans = find(["/usr/share/fonts/**/InterTight-Variable*.ttf", "/usr/share/fonts/**/LiberationSans-Regular.ttf"])
mono = find(["/usr/share/fonts/**/IBMPlexMono-Regular.ttf", "/usr/share/fonts/**/DejaVuSansMono.ttf"])

W, H = 1600, 1000
im = Image.new("RGB", (W, H), PAPER)
d = ImageDraw.Draw(im)
F = lambda path, size: ImageFont.truetype(path, size)

d.line([(64, 56), (W - 64, 56)], fill=INK, width=2)
d.text((64, 70), "THE SINGULANT / AI⁴", font=F(sans, 20), fill=INK2)
t = "GEMINI API NEW YEAR HACKATHON"
d.text((W - 64 - d.textlength(t, font=F(sans, 20)), 70), t, font=F(sans, 20), fill=INK2)
d.text((60, 108), "AI⁴ Care Sign-off", font=F(serif, 100), fill=INK)
d.text((64, 236), "Gemini reads the discharge papers and medicine labels. Plain checks flag where they disagree.", font=F(serif_i, 33), fill=INK2)
d.text((64, 280), "A caregiver reviews every flag and signs off. The signed receipt fails if a document is swapped.", font=F(serif_i, 33), fill=INK2)

steps = [("01", "Documents", "Synthetic packet"), ("02", "Gemini reads", "Cited structured output"),
         ("03", "Code checks", "Deterministic flags"), ("04", "Caregiver decides", "Every flag reviewed"),
         ("05", "Signed receipt", "Ed25519, tamper-evident")]
y0 = 356
d.line([(64, y0), (W - 64, y0)], fill=INK, width=1)
cw = (W - 128) / 5
for i, (n, a, b) in enumerate(steps):
    x = 64 + i * cw
    if i:
        d.line([(x, y0), (x, y0 + 76)], fill=RULE, width=1)
    d.text((x + 14, y0 + 9), n, font=F(mono, 16), fill=INK3)
    d.text((x + 14, y0 + 30), a, font=F(sans, 22), fill=INK)
    d.text((x + 14, y0 + 55), b, font=F(sans, 17), fill=INK2)
d.line([(64, y0 + 76), (W - 64, y0 + 76)], fill=RULE, width=1)

def place(path, crop, x, y, w):
    src = Image.open(path).convert("RGB").crop(crop)
    r = w / src.width
    src = src.resize((w, round(src.height * r)), Image.LANCZOS)
    im.paste(src, (x, y))
    d.rectangle([x - 1, y - 1, x + src.width, y + src.height], outline=INK, width=1)
    return src.height

top = 470
# Left: the review queue with the two flags (2x capture, 2480 px wide)
h1 = place(f"{SC}/review.png", (0, 0, 2480, 1330), 64, top, 860)
# Right: binding diagram and the failed verification after a swapped label
h2 = place(f"{SC}/swap.png", (0, 1236, 2480, 2500), 956, top, 580)

d.line([(64, H - 52), (W - 64, H - 52)], fill=RULE, width=1)
d.text((64, H - 40), "care.thesingulant.ai", font=F(mono, 18), fill=INK)
t = "Synthetic demo · Not medical advice"
d.text((W - 64 - d.textlength(t, font=F(mono, 18)), H - 40), t, font=F(mono, 18), fill=FLAG)
im.save(OUT, optimize=True)
print("saved", OUT)
