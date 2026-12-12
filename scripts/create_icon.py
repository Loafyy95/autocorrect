"""Create tray icon for autocorrect."""

from PIL import Image, ImageDraw
from pathlib import Path

def create_icon():
    """Create tray icon in multiple sizes."""
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = []

    for size in sizes:
        img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        margin = max(1, size // 16)
        bbox = [margin, margin, size - margin, size - margin]

        # Green background circle
        draw.ellipse(bbox, fill=(40, 167, 69, 255), outline=(25, 135, 84, 255), width=max(1, size // 32))

        # White checkmark
        check_points = [
            (size * 0.25, size * 0.5),
            (size * 0.45, size * 0.7),
            (size * 0.75, size * 0.3),
        ]
        line_width = max(1, size // 20)
        draw.line([check_points[0], check_points[1]], fill=(255, 255, 255, 255), width=line_width)
        draw.line([check_points[1], check_points[2]], fill=(255, 255, 255, 255), width=line_width)

        images.append(img)

    # Save as ICO
    assets_dir = Path(__file__).parent.parent / "assets"
    assets_dir.mkdir(exist_ok=True)

    ico_path = assets_dir / "icon.ico"
    images[0].save(ico_path, format='ICO', sizes=[(img.width, img.height) for img in images])
    print(f"Created icon: {ico_path}")

    # Also create disabled version
    images_disabled = []
    for size in sizes:
        img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        margin = max(1, size // 16)
        bbox = [margin, margin, size - margin, size - margin]

        # Red background circle
        draw.ellipse(bbox, fill=(220, 53, 69, 255), outline=(200, 35, 51, 255), width=max(1, size // 32))

        # White X
        cross_margin = size * 0.3
        draw.line(
            [(cross_margin, cross_margin), (size - cross_margin, size - cross_margin)],
            fill=(255, 255, 255, 255), width=line_width
        )
        draw.line(
            [(size - cross_margin, cross_margin), (cross_margin, size - cross_margin)],
            fill=(255, 255, 255, 255), width=line_width
        )

        images_disabled.append(img)

    ico_disabled_path = assets_dir / "icon_disabled.ico"
    images_disabled[0].save(ico_disabled_path, format='ICO', sizes=[(img.width, img.height) for img in images_disabled])
    print(f"Created disabled icon: {ico_disabled_path}")


if __name__ == "__main__":
    create_icon()