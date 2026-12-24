"""Local preview preparation for the staged synthetic intake trial."""

from io import BytesIO
from itertools import combinations

from PIL import Image

MAX_PNG_BYTES = 2 * 1024 * 1024
MAX_SOURCE_PIXELS = 4_000_000
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
GAP = 16
Box = tuple[int, int, int, int]


class PreparationError(ValueError):
    """No scan copy could be prepared safely."""


def _validate_box(box: Box, width: int, height: int) -> None:
    if not isinstance(box, tuple) or len(box) != 4 or any(type(n) is not int for n in box):
        raise PreparationError("Select rectangular regions on the original image.")
    left, top, right, bottom = box
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise PreparationError("Every region must have a positive area inside the original image.")


def _overlaps(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def prepare_preview(
    source_png: bytes,
    *,
    name_box: Box,
    identifier_box: Box,
    code_box: Box,
    dob_box: Box | None = None,
) -> bytes:
    """Build a preview from two allowlisted crops using half-open pixel bounds.

    HR must review the final pixels. Geometry cannot identify sensitive text
    inside an incorrectly selected box. This function has no network or storage.
    """
    if (not isinstance(source_png, bytes) or len(source_png) > MAX_PNG_BYTES
        or not source_png.startswith(PNG_SIGNATURE)):
        raise PreparationError("Use a supported PNG of at most 2 MiB.")

    included = [name_box]
    if dob_box is not None:
        included.append(dob_box)
    excluded = (identifier_box, code_box)
    try:
        with Image.open(BytesIO(source_png), formats=("PNG",)) as source:
            width, height = source.size
            if (width * height > MAX_SOURCE_PIXELS or source.n_frames != 1
                or source.mode not in ("RGB", "L") or "transparency" in source.info
                or source.getexif().get(274, 1) != 1):
                raise PreparationError("Use an upright, opaque, single-frame RGB or grayscale PNG.")
            for box in (*included, *excluded):
                _validate_box(box, width, height)
            if any(_overlaps(a, b) for a, b in combinations(included, 2)):
                raise PreparationError("The selected fields must be separate.")
            if any(_overlaps(field, blocked) for field in included for blocked in excluded):
                raise PreparationError("A selected field overlaps an identifier or code region.")
            source.load()
            crops = [source.crop(box).convert("RGB") for box in included]
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise PreparationError("The PNG could not be decoded.") from exc

    width = max(crop.width for crop in crops)
    height = sum(crop.height for crop in crops) + GAP * (len(crops) - 1)
    if width * height > MAX_SOURCE_PIXELS:
        raise PreparationError("The preview is too large.")
    preview = Image.new("RGB", (width, height), "white")
    y = 0
    for crop in crops:
        preview.paste(crop, (0, y))
        y += crop.height + GAP
    output = BytesIO()
    preview.save(output, format="PNG")
    if output.tell() > MAX_PNG_BYTES:
        raise PreparationError("The preview exceeds the intake attachment limit.")
    return output.getvalue()
