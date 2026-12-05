"""Render short-lived CAPTCHA images with bundled Pillow and fonts."""

from io import BytesIO
from random import Random

from PIL import Image, ImageDraw, ImageFont


def render_captcha(answer, seed):
    random = Random(seed)
    width, height = 32 * len(answer) + 32, 68
    image = Image.new("RGB", (width, height), "#faf2df")
    draw = ImageDraw.Draw(image)
    for _ in range(330):
        x, y = random.randrange(width), random.randrange(height)
        draw.point((x, y), fill=random.choice(("#c7bca9", "#d9cbb5", "#a99e98")))
    font = ImageFont.load_default(size=34)
    for index, character in enumerate(answer):
        tile = Image.new("RGBA", (40, 50))
        ImageDraw.Draw(tile).text((20, 25), character, font=font, anchor="mm",
                                  fill=random.choice(("#302747", "#174c46", "#65334a")))
        tile = tile.rotate(random.randint(-22, 22), resample=Image.Resampling.BICUBIC)
        image.paste(tile, (12 + index * 32, random.randint(7, 15)), tile)
    for _ in range(4):
        points = [(x, random.randint(9, height - 10)) for x in range(2, width, max(1, width // 5))]
        draw.line(points, fill=random.choice(("#95829d", "#8d9f9b", "#b7998c")), width=1)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
