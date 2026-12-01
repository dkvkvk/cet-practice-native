"""Export the generated still life to display- and resource-sized images for CI."""
from PIL import Image, ImageOps
from runtime import ASSETS

with Image.open(ASSETS / "study-hero.png") as full:
    source = full.convert("RGB")
    icon = ImageOps.fit(source, (256, 256), centering=(0.49, 0.56), method=Image.Resampling.LANCZOS)
    icon.save(ASSETS / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    source.thumbnail((880, 590), Image.Resampling.LANCZOS)
    source.save(ASSETS / "study-hero-display.jpg", quality=85, optimize=True)
