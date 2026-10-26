from pathlib import Path
import shutil

from PIL import Image, ImageFilter


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "build" / "icon-face-preview.png"
PNG_TARGET = ROOT / "assets" / "deepseek-app.png"
ICO_TARGET = ROOT / "assets" / "deepseek-app.ico"
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def main() -> None:
    if not SOURCE.exists():
        raise FileNotFoundError(f"Previous character icon is missing: {SOURCE}")

    # Keep the exact previous character artwork as the application's source icon.
    shutil.copyfile(SOURCE, PNG_TARGET)

    source = Image.open(SOURCE).convert("RGBA")
    largest = source.resize((256, 256), Image.Resampling.LANCZOS)
    largest = largest.filter(ImageFilter.UnsharpMask(radius=0.7, percent=115, threshold=2))
    largest.save(ICO_TARGET, format="ICO", sizes=[(size, size) for size in SIZES])

    print(f"Restored {PNG_TARGET}")
    print(f"Restored {ICO_TARGET} with {len(SIZES)} icon sizes")


if __name__ == "__main__":
    main()
