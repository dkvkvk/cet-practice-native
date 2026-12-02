"""Export the generated still life to display- and resource-sized images for CI."""
from hashlib import sha1
from io import BytesIO
from urllib.request import Request, urlopen

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageDraw, ImageOps
from runtime import ASSETS

with Image.open(ASSETS / "study-hero.png") as full:
    source = full.convert("RGB")
    setup = ImageOps.fit(source, (492, 942), centering=(0.53, 0.51), method=Image.Resampling.LANCZOS)
    setup.save(ASSETS / "setup-hero.png", optimize=True)

icon = Image.new("RGBA", (256, 256))
mark = ImageDraw.Draw(icon)
mark.rounded_rectangle((7, 7, 248, 248), radius=50, fill="#254D8E")
mark.arc((66, 63, 193, 192), 42, 318, fill="white", width=25)
icon.save(ASSETS / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
icon.resize((96, 96), Image.Resampling.LANCZOS).save(ASSETS / "setup-icon.png", optimize=True)


def source_asset(filename, expected):
    ref = "2894aab31764f10f29c421bdfd2340d3b382d384"
    url = f"https://raw.githubusercontent.com/google/fonts/{ref}/ofl/notosanssc/{filename}"
    with urlopen(Request(url, headers={"User-Agent": "CETPracticeDesktop-CI"}), timeout=60) as stream:
        data = stream.read()
    if sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != expected:
        raise RuntimeError("Pinned font file failed integrity verification")
    return data


ttf_bytes = source_asset("NotoSansSC%5Bwght%5D.ttf", "fb0637bafbcd804fe32152370a1225990745b4bc")
# Include common Chinese characters, Latin, punctuation and all desktop UI strings.
common = "".join(bytes((a, b)).decode("gb2312", errors="ignore")
                 for a in range(0xA1, 0xF8) for b in range(0xA1, 0xFF))
texts = "".join(path.read_text(encoding="utf-8-sig") for path in ASSETS.parent.glob("*.py"))
texts += (ASSETS / "words.tsv").read_text(encoding="utf-8-sig")
unicodes = set(range(32, 256)) | {ord(ch) for ch in common + texts}

for weight, style_name, ps_suffix, out_name in (
    (400, "Regular", "Regular", "CETStudySans.ttf"),
    (650, "Bold", "Bold", "CETStudySans-Bold.ttf"),
):
    font = TTFont(BytesIO(ttf_bytes))
    options = subset.Options()
    options.name_IDs = ["*"]
    minimize = subset.Subsetter(options=options)
    minimize.populate(unicodes=unicodes)
    minimize.subset(font)
    font = instantiateVariableFont(font, {"wght": weight}, inplace=True)
    names = font["name"]
    custom = {
        1: "CET Study Sans", 2: style_name, 3: f"CET Study Sans {style_name} 2.0",
        4: f"CET Study Sans {style_name}", 6: f"CETStudySans-{ps_suffix}",
        16: "CET Study Sans", 17: style_name, 21: "CET Study Sans", 22: style_name,
    }
    for record in names.names:
        if record.nameID in custom:
            record.string = custom[record.nameID]
    for code, text in custom.items():
        names.setName(text, code, 3, 1, 0x409)
    font.save(ASSETS / out_name)

(ASSETS / "OFL-NotoSansSC.txt").write_bytes(source_asset("OFL.txt", "1c9f43281b8f216c5461fe9ac729afbade7724e4"))
