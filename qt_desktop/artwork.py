"""Export artwork and subset/instantiate Scheme A SIL OFL 1.1 open-source typography for CI."""
from hashlib import sha1, sha256
from io import BytesIO
from urllib.request import Request, urlopen

from fontTools import subset
from fontTools.ttLib import TTFont, newTable
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageDraw, ImageOps
from runtime import ASSETS

with Image.open(ASSETS / "study-hero.png") as full:
    source = full.convert("RGB")
    setup = ImageOps.fit(source, (492, 942), centering=(0.53, 0.51), method=Image.Resampling.LANCZOS)
    setup.save(ASSETS / "setup-hero.png", optimize=True)

def render_app_icon(size=1024):
    """Render the rounded Verba Folio open-parchment + gold-ribbon icon at supersampled resolution."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    grad = Image.new("RGBA", (size, size))
    gdraw = ImageDraw.Draw(grad)
    c1, c2 = (43, 92, 162), (26, 56, 108)
    for y in range(size):
        t = y / (size - 1)
        gdraw.line(
            [(0, y), (size, y)],
            fill=(int(c1[0] + (c2[0] - c1[0]) * t), int(c1[1] + (c2[1] - c1[1]) * t), int(c1[2] + (c2[2] - c1[2]) * t), 255),
        )
    mask = Image.new("L", (size, size), 0)
    pad, radius = int(size * 0.035), int(size * 0.24)
    ImageDraw.Draw(mask).rounded_rectangle((pad, pad, size - pad, size - pad), radius=radius, fill=255)
    img.paste(grad, (0, 0), mask)

    cx = size // 2
    top_y, bot_y = int(size * 0.25), int(size * 0.76)
    page_w, corner_r = int(size * 0.32), int(size * 0.055)

    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (cx - page_w - 10, top_y + 18, cx + page_w + 10, bot_y + 24),
        radius=corner_r + 12,
        fill=(10, 22, 46, 85),
    )
    img = Image.alpha_composite(img, shadow)
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle((cx - page_w, top_y, cx + int(size * 0.015), bot_y), radius=corner_r, fill=(250, 246, 236, 255))
    draw.rounded_rectangle((cx - int(size * 0.015), top_y, cx + page_w, bot_y), radius=corner_r, fill=(239, 232, 216, 255))
    draw.line([(cx, top_y + int(size * 0.025)), (cx, bot_y - int(size * 0.025))], fill=(196, 185, 164, 210), width=max(6, size // 128))

    line_x1, line_x2 = cx - page_w + int(size * 0.065), cx - int(size * 0.055)
    for idx in range(3):
        ly = top_y + int(size * (0.14 + idx * 0.11))
        end_x = line_x2 if idx < 2 else line_x1 + int((line_x2 - line_x1) * 0.68)
        draw.rounded_rectangle((line_x1, ly, end_x, ly + int(size * 0.024)), radius=int(size * 0.012), fill=(195, 186, 170, 200))

    bm_x1, bm_x2 = cx + int(size * 0.13), cx + int(size * 0.225)
    bm_y1, bm_y2 = top_y - int(size * 0.018), top_y + int(size * 0.25)
    bm_mid = (bm_x1 + bm_x2) // 2
    draw.polygon(
        [(bm_x1, bm_y1), (bm_x2, bm_y1), (bm_x2, bm_y2), (bm_mid, bm_y2 - int(size * 0.055)), (bm_x1, bm_y2)],
        fill=(214, 158, 72, 255),
    )

    r_x1, r_x2 = cx + int(size * 0.055), cx + page_w - int(size * 0.065)
    for idx in range(2):
        ly = top_y + int(size * (0.31 + idx * 0.105))
        end_x = r_x2 if idx == 0 else r_x1 + int((r_x2 - r_x1) * 0.72)
        draw.rounded_rectangle((r_x1, ly, end_x, ly + int(size * 0.024)), radius=int(size * 0.012), fill=(184, 174, 156, 200))
    return img


icon_hi = render_app_icon(1024)
icon = icon_hi.resize((256, 256), Image.Resampling.LANCZOS)
icon.save(ASSETS / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
icon_hi.resize((96, 96), Image.Resampling.LANCZOS).save(ASSETS / "setup-icon.png", optimize=True)

GOOGLE_FONTS_REF = "38f49ace70adb7c6cfa5953562eba3fd59a01cb7"


def _fetch_url(url):
    with urlopen(Request(url, headers={"User-Agent": "CETPracticeDesktop-CI"}), timeout=120) as stream:
        return stream.read()


def google_font_asset(rel_path, expected_sha1):
    url = f"https://raw.githubusercontent.com/google/fonts/{GOOGLE_FONTS_REF}/{rel_path}"
    data = _fetch_url(url)
    digest = sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
    if digest != expected_sha1:
        raise RuntimeError(f"Pinned Google Font failed SHA-1 check: {rel_path} ({digest})")
    return data


def release_asset(url, expected_sha256):
    data = _fetch_url(url)
    digest = sha256(data).hexdigest()
    if digest != expected_sha256:
        raise RuntimeError(f"Pinned release asset failed SHA-256 check: {url} ({digest})")
    return data


# Cover GB2312 CJK, extended Latin and IPA, punctuation, fullwidth forms, and desktop/wordbook text.
common = "".join(bytes((a, b)).decode("gb2312", errors="ignore") for a in range(0xA1, 0xF8) for b in range(0xA1, 0xFF))
texts = "".join(path.read_text(encoding="utf-8-sig") for path in ASSETS.parent.glob("*.py"))
texts += (ASSETS / "words.tsv").read_text(encoding="utf-8-sig")
CJK_UNICODES = (
    set(range(0x0020, 0x0370))
    | set(range(0x2000, 0x2070))
    | set(range(0x3000, 0x3040))
    | set(range(0xFF00, 0xFFF0))
    | {ord(ch) for ch in common + texts}
)


def _finalize_ttf(font, family, style, ps_name, out_name, *, bold=False, italic=False):
    names = font["name"]
    custom = {
        1: family,
        2: style,
        3: f"{family} {style} 2.5",
        4: f"{family} {style}",
        6: ps_name,
        16: family,
        17: style,
        21: family,
        22: style,
    }
    for record in names.names:
        if record.nameID in custom:
            record.string = custom[record.nameID]
    for code, text in custom.items():
        names.setName(text, code, 3, 1, 0x409)
    if "OS/2" in font:
        os2 = font["OS/2"]
        os2.usWeightClass = 700 if bold else 400
        sel = os2.fsSelection & ~(0x01 | 0x20 | 0x40)
        if bold:
            sel |= 0x20
        if italic:
            sel |= 0x01
        if not (bold or italic):
            sel |= 0x40
        os2.fsSelection = sel
    if "head" in font:
        mac = 0
        if bold:
            mac |= 0x01
        if italic:
            mac |= 0x02
        font["head"].macStyle = mac
    gasp = newTable("gasp")
    gasp.version = 1
    gasp.gaspRange = {65535: 0x000F}
    font["gasp"] = gasp
    font.save(ASSETS / out_name)


def _build_subset(ttf_bytes, family, style, ps_name, out_name, *, axes=None, bold=False, italic=False):
    font = TTFont(BytesIO(ttf_bytes))
    options = subset.Options()
    options.name_IDs = ["*"]
    sub = subset.Subsetter(options=options)
    sub.populate(unicodes=CJK_UNICODES)
    sub.subset(font)
    if axes:
        font = instantiateVariableFont(font, axes, inplace=True)
    _finalize_ttf(font, family, style, ps_name, out_name, bold=bold, italic=italic)


def _build_static_var(ttf_bytes, family, style, ps_name, out_name, *, axes, bold=False, italic=False):
    font = TTFont(BytesIO(ttf_bytes))
    font = instantiateVariableFont(font, axes, inplace=True)
    _finalize_ttf(font, family, style, ps_name, out_name, bold=bold, italic=italic)


# 1. CJK Sans: Noto Sans SC -> CET Study Sans (boosted optical weight for ClearType)
noto_sans_sc = google_font_asset("ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf", "fb0637bafbcd804fe32152370a1225990745b4bc")
_build_subset(noto_sans_sc, "CET Study Sans", "Regular", "CETStudySans-Regular", "CETStudySans.ttf", axes={"wght": 470})
_build_subset(noto_sans_sc, "CET Study Sans", "Bold", "CETStudySans-Bold", "CETStudySans-Bold.ttf", axes={"wght": 700}, bold=True)
(ASSETS / "OFL-NotoSansSC.txt").write_bytes(google_font_asset("ofl/notosanssc/OFL.txt", "1c9f43281b8f216c5461fe9ac729afbade7724e4"))

# 2. CJK Display Serif: Noto Serif SC -> CET Study Serif
noto_serif_sc = google_font_asset("ofl/notoserifsc/NotoSerifSC%5Bwght%5D.ttf", "eab063faf229160a52d3760f5555150e4eb9e5bf")
_build_subset(noto_serif_sc, "CET Study Serif", "Regular", "CETStudySerif-Regular", "CETStudySerif.ttf", axes={"wght": 470})
_build_subset(noto_serif_sc, "CET Study Serif", "Bold", "CETStudySerif-Bold", "CETStudySerif-Bold.ttf", axes={"wght": 700}, bold=True)
(ASSETS / "OFL-NotoSerifSC.txt").write_bytes(google_font_asset("ofl/notoserifsc/OFL.txt", "94d1bf7b52481343e2983fb7751e8b7abe1ea07b"))

# 3. CJK Reading Kai: LXGW WenKai Lite v1.530 -> CET Study Kai
wenkai_reg = release_asset(
    "https://github.com/lxgw/LxgwWenKai-Lite/releases/download/v1.530/LXGWWenKaiLite-Regular.ttf",
    "f799a538a3355877e597a0ae04050e897932c9ae7689eb9227c2953c5dd549ea",
)
wenkai_med = release_asset(
    "https://github.com/lxgw/LxgwWenKai-Lite/releases/download/v1.530/LXGWWenKaiLite-Medium.ttf",
    "9282063131640c9558a102560cf6d6f8ecc4bb441e74f2bcff032ce4786238d0",
)
_build_subset(wenkai_med, "CET Study Kai", "Regular", "CETStudyKai-Regular", "CETStudyKai.ttf")
_build_subset(wenkai_med, "CET Study Kai", "Bold", "CETStudyKai-Bold", "CETStudyKai-Bold.ttf", bold=True)
wenkai_ofl = _fetch_url("https://raw.githubusercontent.com/lxgw/LxgwWenKai-Lite/main/OFL.txt")
if sha1(f"blob {len(wenkai_ofl)}\0".encode() + wenkai_ofl).hexdigest() != "44deedc1d7863c357e533e0b9cb1a2b47ad7b850":
    raise RuntimeError("Pinned LXGW WenKai OFL license failed SHA-1 check")
(ASSETS / "OFL-LXGWWenKai.txt").write_bytes(wenkai_ofl)

# 4. Latin UI Sans: IBM Plex Sans
plex_sans = google_font_asset("ofl/ibmplexsans/IBMPlexSans%5Bwdth%2Cwght%5D.ttf", "30f837e8b02e8ecddce6cbebc425b1f422392515")
plex_sans_it = google_font_asset("ofl/ibmplexsans/IBMPlexSans-Italic%5Bwdth%2Cwght%5D.ttf", "35722e5e79e3616407f479ece5c60c39c1efd68f")
_build_static_var(plex_sans, "IBM Plex Sans", "Regular", "IBMPlexSans-Regular", "IBMPlexSans-Regular.ttf", axes={"wdth": 100, "wght": 450})
_build_static_var(plex_sans, "IBM Plex Sans", "Bold", "IBMPlexSans-Bold", "IBMPlexSans-Bold.ttf", axes={"wdth": 100, "wght": 680}, bold=True)
_build_static_var(plex_sans_it, "IBM Plex Sans", "Italic", "IBMPlexSans-Italic", "IBMPlexSans-Italic.ttf", axes={"wdth": 100, "wght": 440}, italic=True)
(ASSETS / "OFL-IBMPlex.txt").write_bytes(google_font_asset("ofl/ibmplexsans/OFL.txt", "c35c4c618fab33da8695177b3a6cefe0810b7b28"))

# 5. Latin Editorial Serif: Newsreader
newsreader = google_font_asset("ofl/newsreader/Newsreader%5Bopsz%2Cwght%5D.ttf", "ad4a9a8c44ec328c80b61c773f1ba02f6b5ed292")
newsreader_it = google_font_asset("ofl/newsreader/Newsreader-Italic%5Bopsz%2Cwght%5D.ttf", "d25879656a601d44c49836f9e773d100190c62e1")
_build_static_var(newsreader, "Newsreader", "Regular", "Newsreader-Regular", "Newsreader-Regular.ttf", axes={"opsz": 16, "wght": 440})
_build_static_var(newsreader, "Newsreader", "Bold", "Newsreader-Bold", "Newsreader-Bold.ttf", axes={"opsz": 24, "wght": 700}, bold=True)
_build_static_var(newsreader_it, "Newsreader", "Italic", "Newsreader-Italic", "Newsreader-Italic.ttf", axes={"opsz": 16, "wght": 440}, italic=True)
(ASSETS / "OFL-Newsreader.txt").write_bytes(google_font_asset("ofl/newsreader/OFL.txt", "d2d4f407109e9c74b8ab502fc79b912408ab8e41"))

# 6. Monospace: IBM Plex Mono (static TTFs)
(ASSETS / "IBMPlexMono-Regular.ttf").write_bytes(
    google_font_asset("ofl/ibmplexmono/IBMPlexMono-Regular.ttf", "0c9770d5183ba60dc4350d3e011b782a320761ae")
)
(ASSETS / "IBMPlexMono-Bold.ttf").write_bytes(
    google_font_asset("ofl/ibmplexmono/IBMPlexMono-Bold.ttf", "17b406d221e7f27179344707bd543fb8470728ac")
)

# 7. Scheme B & C UI Sans: Inter
inter = google_font_asset("ofl/inter/Inter%5Bopsz%2Cwght%5D.ttf", "047c92f6e2212473dc436020afed689527076d44")
inter_it = google_font_asset("ofl/inter/Inter-Italic%5Bopsz%2Cwght%5D.ttf", "c177578428248f08eedcc60e292acc6f414c2167")
_build_static_var(inter, "Inter", "Regular", "Inter-Regular", "Inter-Regular.ttf", axes={"opsz": 16, "wght": 450})
_build_static_var(inter, "Inter", "Bold", "Inter-Bold", "Inter-Bold.ttf", axes={"opsz": 16, "wght": 680}, bold=True)
_build_static_var(inter_it, "Inter", "Italic", "Inter-Italic", "Inter-Italic.ttf", axes={"opsz": 16, "wght": 440}, italic=True)
(ASSETS / "OFL-Inter.txt").write_bytes(google_font_asset("ofl/inter/OFL.txt", "21f6aff961064c2e429f570995e446bcdd555422"))

# 8. Scheme B E-Book Serif: Literata
literata = google_font_asset("ofl/literata/Literata%5Bopsz%2Cwght%5D.ttf", "0a81b4984a4a4eb101e0ddc28babc85bb137efef")
literata_it = google_font_asset("ofl/literata/Literata-Italic%5Bopsz%2Cwght%5D.ttf", "8690209cd1bb4d9be1c1a0e976ee2f740c94093b")
_build_static_var(literata, "Literata", "Regular", "Literata-Regular", "Literata-Regular.ttf", axes={"opsz": 16, "wght": 440})
_build_static_var(literata, "Literata", "Bold", "Literata-Bold", "Literata-Bold.ttf", axes={"opsz": 24, "wght": 700}, bold=True)
_build_static_var(literata_it, "Literata", "Italic", "Literata-Italic", "Literata-Italic.ttf", axes={"opsz": 16, "wght": 440}, italic=True)
(ASSETS / "OFL-Literata.txt").write_bytes(google_font_asset("ofl/literata/OFL.txt", "9d3b4e3b1e9068fbda799f57833ff831d05cc271"))

# 9. Scheme C Calligraphic Title Serif: Lora
lora = google_font_asset("ofl/lora/Lora%5Bwght%5D.ttf", "ee1914c3746140523de2940d267ec2215bd85d5b")
lora_it = google_font_asset("ofl/lora/Lora-Italic%5Bwght%5D.ttf", "e973ccf7e5c69a831090c729a0dc2c592f42f4cc")
_build_static_var(lora, "Lora", "Regular", "Lora-Regular", "Lora-Regular.ttf", axes={"wght": 460})
_build_static_var(lora, "Lora", "Bold", "Lora-Bold", "Lora-Bold.ttf", axes={"wght": 700}, bold=True)
_build_static_var(lora_it, "Lora", "Italic", "Lora-Italic", "Lora-Italic.ttf", axes={"wght": 460}, italic=True)
(ASSETS / "OFL-Lora.txt").write_bytes(google_font_asset("ofl/lora/OFL.txt", "d0ce7fe062e60eaa92c4af3ee1bebe81c5141b4e"))

# 10. Scheme C Transitional Reading Serif: Source Serif 4
source_serif = google_font_asset("ofl/sourceserif4/SourceSerif4%5Bopsz%2Cwght%5D.ttf", "40bbb58cb58e893ad0470f0bb291e096c73d3554")
source_serif_it = google_font_asset("ofl/sourceserif4/SourceSerif4-Italic%5Bopsz%2Cwght%5D.ttf", "ccb969aa6847e1169ff9c8c8bdc28daff6966861")
_build_static_var(source_serif, "Source Serif 4", "Regular", "SourceSerif4-Regular", "SourceSerif4-Regular.ttf", axes={"opsz": 16, "wght": 440})
_build_static_var(source_serif, "Source Serif 4", "Bold", "SourceSerif4-Bold", "SourceSerif4-Bold.ttf", axes={"opsz": 24, "wght": 700}, bold=True)
_build_static_var(source_serif_it, "Source Serif 4", "Italic", "SourceSerif4-Italic", "SourceSerif4-Italic.ttf", axes={"opsz": 16, "wght": 440}, italic=True)
(ASSETS / "OFL-SourceSerif4.txt").write_bytes(google_font_asset("ofl/sourceserif4/OFL.txt", "318074ec9d43c936a56ee1dae92999f4df073ce8"))

# 11. Scheme B & C Monospace: JetBrains Mono
jb_mono = google_font_asset("ofl/jetbrainsmono/JetBrainsMono%5Bwght%5D.ttf", "aa310be8b717fe3774f9444dd89d5f4101cc6d10")
_build_static_var(jb_mono, "JetBrains Mono", "Regular", "JetBrainsMono-Regular", "JetBrainsMono-Regular.ttf", axes={"wght": 460})
_build_static_var(jb_mono, "JetBrains Mono", "Bold", "JetBrainsMono-Bold", "JetBrainsMono-Bold.ttf", axes={"wght": 700}, bold=True)
(ASSETS / "OFL-JetBrainsMono.txt").write_bytes(google_font_asset("ofl/jetbrainsmono/OFL.txt", "821a3dac22aff15a1f1c9689a1d79c45bb58ca39"))
