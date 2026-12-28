"""Read enrollment documents locally and emit only allowlisted suggestions."""
from collections import defaultdict
from contextlib import closing
from datetime import date
from io import BytesIO
from pathlib import Path
from time import monotonic
import re

from PIL import Image, ImageOps

from .scan_results import normalize_name, normalize_dob

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_PAGES = 4
MAX_FILES = 6
MIN_CONFIDENCE = 85
ROUTING_CATEGORIES = {"aadhaar", "bank", "pan", "other"}
GENDER = {"female": "Female", "male": "Male", "transgender": "Transgender",
          "other": "Other"}
LABELS = {
    "first name": "first_name", "middle name": "middle_name", "last name": "last_name",
    "name": "full_name", "full name": "full_name", "date of birth": "date_of_birth",
    "dob": "date_of_birth", "gender": "gender", "sex": "gender",
    "address": "address", "pin code": "pin_code", "pincode": "pin_code", "pin": "pin_code",
    "aadhaar number": "aadhaar_number", "uid": "aadhaar_number",
    "account holder": "account_holder", "account holder name": "account_holder",
    "account number": "account_number", "account no": "account_number",
    "a/c no": "account_number", "a/c number": "account_number", "account name": "account_holder",
    "ifsc": "ifsc", "ifsc code": "ifsc", "pan": "pan", "pan number": "pan",
}
ACCEPTED_BY_CATEGORY = {
    "aadhaar": {"first_name", "middle_name", "last_name", "full_name", "date_of_birth",
                "gender", "address", "pin_code", "aadhaar_number"},
    "bank": {"account_holder", "account_number", "ifsc"},
    "pan": {"pan"},
    "other": set(),
}

class ScanUnavailable(Exception):
    """A scan could not safely be prepared."""


def normalize_field(field, value):
    if not isinstance(value, str) or len(value) > 240:
        return None
    value = " ".join(value.split())
    if field in {"first_name", "middle_name", "last_name", "full_name", "account_holder"}:
        return normalize_name(value)
    if field == "date_of_birth":
        native_date = normalize_dob(value)
        if native_date:
            return native_date
        match = re.fullmatch(r"([0-3]\d)[/-]([01]\d)[/-](\d{4})", value)
        if match:
            day, month, year = map(int, match.groups())
            try:
                return normalize_dob(date(year, month, day).isoformat())
            except ValueError:
                return None
        return None
    if field == "gender":
        return GENDER.get(value.casefold())
    if field == "address":
        if not value or not any(c.isalpha() for c in value):
            return None
        if re.search(r"(?:\d[ -]?){7,}", value):
            return None
        return value
    if field in {"pin_code", "aadhaar_number", "account_number"}:
        value = re.sub(r"[ -]", "", value)
        formats = {"pin_code": r"[1-9]\d{5}", "aadhaar_number": r"[2-9]\d{11}",
                   "account_number": r"\d{6,20}"}
        return value if value.isascii() and re.fullmatch(formats[field], value) else None
    value = value.upper()
    formats = {"ifsc": r"[A-Z]{4}0[A-Z0-9]{6}", "pan": r"[A-Z]{5}\d{4}[A-Z]"}
    return value if field in formats and value.isascii() and re.fullmatch(formats[field], value) else None


def stable_values(values):
    return {key: next(iter(samples.values())) for key, samples in values.items() if len(samples) == 1}


def classify(lines):
    text = " ".join(line.casefold() for line in lines)
    categories = []
    if re.search(r"\baadhaar\b|\buidai\b|unique identification authority", text):
        categories.append("aadhaar")
    if re.search(r"\bifsc\b", text) and re.search(r"\b(?:account|a/c) (?:number|no|holder|name)\b|\bpassbook\b", text):
        categories.append("bank")
    if re.search(r"\bpermanent account number\b|\bpan card\b", text):
        categories.append("pan")
    return categories[0] if len(categories) == 1 else "other"


def read_lines(lines):
    confident = [" ".join(text.split()) for text, confidence in lines if confidence >= MIN_CONFIDENCE]
    kind = classify(confident)
    result = defaultdict(dict)
    if kind == "other":
        return kind, result
    reading_address = False
    address_parts = []
    for line in confident:
        match = re.fullmatch(r"([A-Za-z/ ]+?)\.?\s*[:.-]\s*(.+)", line)
        if match:
            label, value = match.groups()
            field = LABELS.get(label.lower().strip())
            reading_address = field == "address"
            if reading_address:
                address_parts.append(value)
                continue
            if kind == "bank" and field == "full_name":
                field = "account_holder"
        elif kind == "aadhaar" and normalize_field("gender", line):
            field, value = "gender", line
        elif kind == "aadhaar" and re.fullmatch(r"[2-9]\d{3} \d{4} \d{4}", line):
            field, value = "aadhaar_number", line
        elif kind == "pan" and re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", line):
            field, value = "pan", line
        elif reading_address and kind == "aadhaar" and len(address_parts) < 4 and any(c.isalpha() for c in line):
            address_parts.append(line)
            continue
        else:
            reading_address = False
            continue
        if field not in ACCEPTED_BY_CATEGORY[kind]:
            continue
        clean = normalize_field(field, value)
        if clean:
            result[field][clean.casefold()] = clean
    if kind == "aadhaar" and address_parts:
        address = normalize_field("address", ", ".join(address_parts))
        if address:
            result["address"][address.casefold()] = address
            pins = set(re.findall(r"(?<!\d)[1-9]\d{5}(?!\d)", address))
            if len(pins) == 1:
                pin = next(iter(pins))
                result["pin_code"][pin] = pin
    return kind, result


def local_pages(data):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise ScanUnavailable()
    if data.startswith(b"%PDF-"):
        import pypdfium2
        with pypdfium2.PdfDocument(data) as pdf:
            if len(pdf) < 1 or len(pdf) > MAX_PAGES:
                raise ScanUnavailable()
            for page in pdf:
                with closing(page):
                    width, height = page.get_size()
                    if not 0 < width <= 2000 or not 0 < height <= 2000:
                        raise ScanUnavailable()
                    with closing(page.render(scale=2.0)) as bitmap:
                        yield bitmap.to_pil().convert("L")
        return
    with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as image:
        if getattr(image, "n_frames", 1) != 1 or image.width * image.height > MAX_PIXELS:
            raise ScanUnavailable()
        yield ImageOps.exif_transpose(image).convert("L")


def language_data_directory(tessdata=None):
    if tessdata is None:
        directory = Path(__file__).resolve().parent / "tessdata"
    elif isinstance(tessdata, str) and Path(tessdata).is_absolute():
        directory = Path(tessdata)
    else:
        raise ScanUnavailable()
    if not (directory / "eng.traineddata").is_file():
        raise ScanUnavailable()
    return str(directory)


def read_document(data, tessdata, deadline=None):
    """Return bounded high-confidence OCR lines grouped by page."""
    from tesserocr import PyTessBaseAPI, PSM, RIL
    if deadline is not None and monotonic() >= deadline:
        raise ScanUnavailable()
    tessdata = language_data_directory(tessdata)
    try:
        with PyTessBaseAPI(path=tessdata, lang="eng", psm=PSM.AUTO) as engine:
            for page in local_pages(data):
                engine.SetImage(page)
                budget_ms = 6000 if deadline is None else min(6000, int((deadline - monotonic()) * 1000))
                if budget_ms < 1 or not engine.Recognize(timeout=budget_ms):
                    raise ScanUnavailable()
                iterator = engine.GetIterator()
                lines = []
                if iterator:
                    while True:
                        text = iterator.GetUTF8Text(RIL.TEXTLINE)
                        if text and len(text) <= 400:
                            lines.append((text, iterator.Confidence(RIL.TEXTLINE)))
                        if len(lines) >= 200 or not iterator.Next(RIL.TEXTLINE):
                            break
                yield lines
    except (OSError, ValueError, RuntimeError, SyntaxError, OverflowError, Image.DecompressionBombError):
        raise ScanUnavailable() from None


def scan_batch(documents, read_pages):
    if not 0 < len(documents) <= MAX_FILES:
        raise ScanUnavailable()
    seen = defaultdict(dict)
    summaries = []
    for file_id, data in documents:
        document_values = defaultdict(dict)
        kinds = set()
        try:
            for lines in read_pages(data):
                kind, values = read_lines(lines)
                if kind != "other":
                    kinds.add(kind)
                for field, proposals in values.items():
                    document_values[field].update(proposals)
        except (ScanUnavailable, ImportError):
            kinds.clear()
        if len(kinds) == 1:
            kind = next(iter(kinds))
            for field, proposals in document_values.items():
                seen[field].update(proposals)
        else:
            kind = "other"
            document_values.clear()
        summaries.append({
            "id": file_id, "type": kind,
            "status": "Review" if stable_values(document_values) else "Retake or enter manually",
        })
    return {
        "documents": summaries, "suggestions": stable_values(seen),
        "uncertain": sorted(key for key, samples in seen.items() if len(samples) > 1),
    }
