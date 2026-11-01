from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
ASSET_DIR = ROOT / "src" / "agent_switcher" / "gui" / "assets"


def _icon(size: int = 1024) -> Image.Image:
    scale = size / 256
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def box(values: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        return tuple(round(value * scale) for value in values)

    draw.rounded_rectangle(box((12, 12, 244, 244)), radius=round(54 * scale), fill="#142044")
    top = [(57, 73), (169, 73), (147, 51), (164, 34), (215, 85), (164, 136), (147, 119), (169, 97), (57, 97)]
    bottom = [(199, 159), (87, 159), (109, 137), (92, 120), (41, 171), (92, 222), (109, 205), (87, 183), (199, 183)]
    draw.polygon([(round(x * scale), round(y * scale)) for x, y in top], fill="#2DD4E7")
    draw.polygon([(round(x * scale), round(y * scale)) for x, y in bottom], fill="#B38AF4")
    draw.ellipse(box((48, 73, 72, 97)), fill="#ECFEFF")
    draw.ellipse(box((184, 159, 208, 183)), fill="#FAF5FF")
    return image


def main() -> None:
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    image = _icon()
    image.resize((256, 256), Image.Resampling.LANCZOS).save(ASSET_DIR / "agent-switcher.png")
    image.save(
        ASSET_DIR / "agent-switcher.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )


if __name__ == "__main__":
    main()
