import os
import io
import hashlib
from pathlib import Path
import pdfplumber
import pytesseract
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

MAX_PDF_PAGES = 500
MAX_OCR_PAGES = 150


class PdfPageLimitError(ValueError):
    """A PDF is too long to process in a generation job."""


# Tesseract ships outside PATH on Windows, so pytesseract can't find it by
# default; OCR then fails silently and process_module_file_v2 returns empty
# text for any scanned/image-only PDF. ANDYHUB_TESSERACT_CMD overrides the
# path for machines where it's installed elsewhere (or already on PATH).
_default_tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
_tesseract_cmd = os.environ.get("ANDYHUB_TESSERACT_CMD", _default_tesseract_cmd)
if os.path.exists(_tesseract_cmd):
    pytesseract.pytesseract.tesseract_cmd = _tesseract_cmd

EXTRACTION_CACHE_DIR = Path(
    os.environ.get(
        "ANDYHUB_EXTRACTION_CACHE_DIR",
        Path(__file__).resolve().parent / "extraction_cache",
    )
)


def content_hash(file_path: str | os.PathLike[str]) -> str:
    """Return a stable SHA-256 for an uploaded module without loading it all at once."""

    digest = hashlib.sha256()
    with open(file_path, "rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def get_cache_filename(file_path: str | os.PathLike[str]) -> str:
    """Store extraction text by source content, independent of the upload filename."""

    # Older PDF cache entries were extracted without page or OCR limits.
    suffix = f".pdf-{MAX_PDF_PAGES}-{MAX_OCR_PAGES}" if Path(file_path).suffix.lower() == ".pdf" else ""
    return str(EXTRACTION_CACHE_DIR / f"{content_hash(file_path)}{suffix}.txt")


def _scan_pdf_page(page, page_number):
    print(f"  -> Scanning image on PDF page {page_number}...")
    try:
        image = page.to_image(resolution=300).original
        text = pytesseract.image_to_string(image)
        if text.strip():
            return "\n[Scanned from Image]:\n" + text + "\n\n"
    except Exception as e:
        print(f"  [Warning] Failed to OCR image on page {page_number}: {e}")
    return ""


def extract_text_from_pdf(file_path, cache_file):
    extracted_text = ""
    scan_pages = 0
    try:
        # Request one extra page to detect oversize PDFs without building every page.
        with pdfplumber.open(file_path, pages=range(1, MAX_PDF_PAGES + 2)) as pdf:
            if len(pdf.pages) > MAX_PDF_PAGES:
                raise PdfPageLimitError(f"This PDF has more than {MAX_PDF_PAGES} pages. Split it into smaller files.")

            for page_number, page in enumerate(pdf.pages, start=1):
                text = page.extract_text() or ""
                page_text = text + "\n\n" if text else ""
                if len(text.strip()) < 50:
                    scan_pages += 1
                    if scan_pages <= MAX_OCR_PAGES:
                        page_text += _scan_pdf_page(page, page_number)
                    elif scan_pages == MAX_OCR_PAGES + 1:
                        page_text += f"OCR stopped after {MAX_OCR_PAGES} pages. Later images were not scanned.\n\n"

                extracted_text += page_text
                
                # INCREMENTAL SAVE: Write to hard drive immediately!
                with open(cache_file, "a", encoding="utf-8") as f:
                    f.write(page_text)

        return extracted_text
    except PdfPageLimitError:
        raise
    except Exception as e:
        return f"Error reading PDF: {e}"

def extract_text_from_pptx(file_path, cache_file):
    extracted_text = ""
    try:
        prs = Presentation(file_path)
        for i, slide in enumerate(prs.slides):
            slide_text = ""
            for shape in slide.shapes:
                if hasattr(shape, "text"):
                    slide_text += shape.text + "\n"
                
                if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                    print(f"  -> Scanning image on PPTX slide {i + 1}...")
                    try:
                        image_bytes = shape.image.blob
                        image = Image.open(io.BytesIO(image_bytes), formats=["PNG", "JPEG", "GIF", "BMP"])
                        ocr_text = pytesseract.image_to_string(image)
                        if ocr_text.strip():
                            slide_text += "\n[Scanned from Image]:\n" + ocr_text + "\n"
                    except Exception as e:
                        print(f"  [Warning] Failed to OCR PPTX image: {e}")
                        
            slide_text += "\n--- Next Slide ---\n\n"
            extracted_text += slide_text
            
            # INCREMENTAL SAVE: Write to hard drive immediately!
            with open(cache_file, "a", encoding="utf-8") as f:
                f.write(slide_text)

        return extracted_text
    except Exception as e:
        return f"Error reading PPTX: {e}"

def process_module_file_v2(file_path):
    """Extract a supported module, reusing a local content-hash cache when possible."""

    _, file_extension = os.path.splitext(file_path)
    file_extension = file_extension.lower()
    
    cache_file = get_cache_filename(file_path)
    os.makedirs(os.path.dirname(cache_file), exist_ok=True)
    
    # Check if a saved text file already exists.
    #
    # Existence alone is not enough. Extraction appends to this file page by
    # page, so a run that failed or was interrupted leaves an empty or partial
    # file behind. Treating that as a complete extraction permanently skips
    # OCR for that module: it can never recover, and generation silently
    # produces nothing. An empty cache entry is therefore a miss, and the
    # stale file is removed so the extraction below can rewrite it.
    if os.path.exists(cache_file):
        with open(cache_file, "r", encoding="utf-8") as f:
            cached = f.read()
        if cached.strip():
            print(f"  [Fast Load] Found saved extraction! Skipping Tesseract for {file_path}...")
            return cached
        print(f"  [Cache] Discarding an empty extraction for {file_path}; re-extracting...")
        try:
            os.remove(cache_file)
        except OSError:
            pass

    if file_extension == '.pdf':
        print(f"Processing PDF: {file_path}...")
        return extract_text_from_pdf(file_path, cache_file)
    elif file_extension == '.pptx':
        print(f"Processing PPTX: {file_path}...")
        return extract_text_from_pptx(file_path, cache_file)
    else:
        return "Unsupported file type. Please upload a PDF or PPTX."
