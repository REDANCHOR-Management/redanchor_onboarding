from io import BytesIO

from PIL import Image, ImageDraw, PngImagePlugin

NAME = (8, 8, 196, 28)
DOB = (8, 40, 156, 60)
IDENTIFIER = (8, 80, 196, 105)
MACHINE_CODE = (212, 78, 248, 114)
CHOICES = dict(name_box=NAME, dob_box=DOB, identifier_box=IDENTIFIER, code_box=MACHINE_CODE)


def worksheet(outside=("#ff00ff", "#00ff00"), mode="RGB", marker="FICTIONAL-IDENTIFIER"):
    image = Image.new(mode, (256, 120), "white")
    draw = ImageDraw.Draw(image)
    draw.text((8, 8), "Name: Fable Example", fill="black")
    draw.text((8, 40), "Date: 1994-06-15", fill="black")
    draw.rectangle((8, 80, 195, 104), fill=outside[0])
    draw.text((10, 83), marker, fill="black")
    draw.rectangle((212, 78, 247, 113), fill=outside[1])
    draw.text((1, 109), "OUTSIDE BOTH CROPS", fill="black")
    info = PngImagePlugin.PngInfo()
    info.add_text("comment", marker)
    out = BytesIO()
    image.save(out, format="PNG", pnginfo=info)
    return out.getvalue()
