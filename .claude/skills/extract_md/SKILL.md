---
name: extract_md
description: >
  Convert .docx or .pdf files to Markdown (.md). Use when the user wants to
  extract, convert, or transform document files into Markdown.
  Triggers: "extract to md", "convert to markdown", "extract md", "/extract_md",
  "pdf to md", "docx to md", "convert document".
---

# Extract to Markdown

Convert `.docx` or `.pdf` files to Markdown (`.md`).

## Supported Conversions

| Source format | Method                  | Preserves                                      |
|---------------|-------------------------|-------------------------------------------------|
| `.docx`       | pypandoc                | Bold, italic, underline, tables, lists, LaTeX math, headings |
| `.pdf`        | pymupdf                 | Text content, headings (heuristic), two-column layout |
| `.pdf` (math) | pymupdf render → image → gpt-5.1 vision | Full layout + math as LaTeX — **best quality** |
| `.pdf` (math, text-only fallback) | pymupdf text + gpt-5.1 reformat | Text content + math reformatted to LaTeX |

## Workflow

### 1. Identify Input Files

- Check the user's message for file paths, `@filename` references, or glob patterns.
- If no file is specified, ask the user which file to convert.
- Validate each input file:
  - **File exists**: Use `os.path.isfile()`. If not found, report the error and stop.
  - **Extension is supported**: Must be `.docx` or `.pdf` (case-insensitive). If unsupported, tell the user which formats are supported and stop.
  - **File is not empty**: Check `os.path.getsize() > 0`. If empty, report and stop.
- For batch conversion (multiple files), process each file individually and report results for all files at the end.

### 2. Determine Output Path

For each input file, resolve the output path using this priority:

1. **User-specified path**: If the user provides an explicit output path or filename, use it.
   - If the user gives a directory (no filename), use the input file's base name with `.md` inside that directory.
   - If the user gives a filename without `.md` extension, append `.md`.
2. **Default**: Same directory as input, same base name, with `.md` extension.
   - Example: `/home/user/docs/report.pdf` becomes `/home/user/docs/report.md`.

Before writing, check if the output file already exists. If it does, warn the user and ask whether to overwrite, unless the user has already indicated they want to overwrite.

### 3. Ensure Dependencies Are Installed

Run the dependency check **before** attempting any conversion.

```bash
# Check and install pypandoc (for DOCX)
python3 -c "import pypandoc" 2>/dev/null || pip install pypandoc --break-system-packages

# Check and install pymupdf (for PDF)
python3 -c "import fitz" 2>/dev/null || pip install pymupdf --break-system-packages

# IMPORTANT: pypandoc requires the pandoc system binary.
# Check it is available:
which pandoc 2>/dev/null || (echo "ERROR: pandoc binary not found. Install with: sudo apt install pandoc (Debian/Ubuntu) or brew install pandoc (macOS)" && exit 1)
```

If installation fails, report the error clearly and stop. Do not attempt conversion without the required libraries.

### 4. Convert the File

#### DOCX to Markdown

```python
import pypandoc
import os
import sys

def docx_to_md(input_path, output_path):
    """Convert a .docx file to Markdown using pypandoc."""
    if not os.path.isfile(input_path):
        print(f"Error: File not found: {input_path}", file=sys.stderr)
        return False

    try:
        pypandoc.convert_file(
            input_path,
            'markdown',
            outputfile=output_path,
            extra_args=['--wrap=none', '--markdown-headings=atx']
        )
    except Exception as e:
        print(f"Error converting {input_path}: {e}", file=sys.stderr)
        return False

    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        print(f"Error: Conversion produced empty output for {input_path}", file=sys.stderr)
        return False

    size_kb = os.path.getsize(output_path) / 1024
    print(f"Success: {output_path} ({size_kb:.1f} KB)")
    return True
```

Notes:
- `--wrap=none` prevents pypandoc from inserting hard line breaks at 72 characters.
- `--markdown-headings=atx` uses `#` style headings instead of underline style.

#### PDF to Markdown (with math via image — RECOMMENDED for academic/scientific PDFs)

**How it works:** pymupdf renders each page to a JPEG image at 2x zoom (144 dpi) and saves it to
the local storage folder synced to `https://storage.quang.io.vn/`. The image URL is then sent to
the local LLM endpoint (`http://localhost:8386/v1/messages`, model `gpt-5.1`) which uses vision
to extract all text and reformat math as proper LaTeX. Temp images are deleted after extraction.

**Why this is better than text extraction:** pymupdf text extraction can garble or lose math symbols,
especially in two-column PDFs. Vision-based extraction sees the actual rendered page, producing
much more accurate LaTeX for complex formulas.

**Requirements:**
- Storage folder: `/home/qv/projects/bak/storage/` (synced to `https://storage.quang.io.vn/`)
- LLM endpoint: `http://localhost:8386/v1/messages` with model `gpt-5.1` (must support vision/image URLs)

**When to use this mode:** Always prefer this for academic/scientific PDFs when the user wants math
as LaTeX. Use the text-only fallback only if the storage/LLM setup is unavailable.

```python
import fitz
import os
import sys
import json
import time
import urllib.request

INPUT_PATH = "..."       # set before running
OUTPUT_PATH = "..."      # set before running
STORAGE_DIR = "/home/qv/projects/bak/storage"
STORAGE_URL = "https://storage.quang.io.vn"
LLM_ENDPOINT = "http://localhost:8386/v1/messages"
LLM_MODEL = "gpt-5.1"

PROMPT = (
    "Extract all text content from this academic paper page into clean markdown.\n"
    "Rules:\n"
    "- Format ALL math: inline with $...$ and block equations with $$...$$ (add \\tag{n} for numbered equations)\n"
    "- Preserve section headings using # ## ###\n"
    "- Remove repeated page headers/footers (journal name, volume, page number at top/bottom)\n"
    "- Return only the markdown, no commentary"
)

def render_page(page, out_path, zoom=2.0):
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat)
    pix.save(out_path)

def extract_page_via_image(img_url):
    payload = {
        "model": LLM_MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image", "source": {"type": "url", "url": img_url, "media_type": "image/jpeg"}}
            ]
        }],
        "max_tokens": 4096
    }
    req = urllib.request.Request(
        LLM_ENDPOINT,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        result = json.loads(resp.read())
        return result["content"][0]["text"]

def pdf_to_md_with_vision(input_path, output_path):
    """Convert PDF to Markdown via page-image rendering + LLM vision extraction."""
    if not os.path.isfile(input_path):
        print(f"Error: File not found: {input_path}", file=sys.stderr)
        return False
    try:
        doc = fitz.open(input_path)
    except Exception as e:
        print(f"Error: Cannot open PDF: {e}", file=sys.stderr)
        return False
    if doc.is_encrypted:
        doc.close()
        print("Error: PDF is password-protected.", file=sys.stderr)
        return False

    pages_md = []
    img_files = []
    total_pages = len(doc)
    base_name = os.path.splitext(os.path.basename(input_path))[0]

    for page_num, page in enumerate(doc, 1):
        img_name = f"{base_name}_page_{page_num:03d}.jpeg"
        img_path = os.path.join(STORAGE_DIR, img_name)
        img_url = f"{STORAGE_URL}/{img_name}"

        print(f"  Page {page_num}/{total_pages}: rendering...", end=" ", flush=True)
        render_page(page, img_path)
        img_files.append(img_path)

        time.sleep(0.5)  # allow storage sync

        print("extracting...", end=" ", flush=True)
        try:
            md = extract_page_via_image(img_url)
            pages_md.append(md)
            print("done")
        except Exception as e:
            print(f"ERROR: {e}")
            pages_md.append(f"<!-- Page {page_num} extraction failed: {e} -->")

        time.sleep(0.3)

    doc.close()

    content = "\n\n---\n\n".join(pages_md)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content)
    size_kb = os.path.getsize(output_path) / 1024
    print(f"\nSuccess: {output_path} ({size_kb:.1f} KB, {total_pages} pages)")

    # Cleanup temp images from storage
    for f in img_files:
        try:
            os.remove(f)
        except:
            pass

    return True
```

#### PDF to Markdown (with math — text-only fallback)

**How it works:** pymupdf extracts raw text (handling two-column layout), then the text is sent
page-by-page to the local LLM endpoint (`http://localhost:8386/v1/messages`, model `gpt-5.1`)
which recognizes math symbols in context and reformats them as proper LaTeX. This is text-in →
text-out; no image/vision is used.

**When to use this mode:** Only if the storage sync setup is unavailable. Quality is lower than
the vision pipeline because pymupdf text extraction may garble complex formulas.

```python
import fitz
import re
import os
import sys
import json
import time
import urllib.request

LLM_ENDPOINT = "http://localhost:8386/v1/messages"
LLM_MODEL = "gpt-5.1"

def extract_page_text_two_col(page):
    """Extract text from a page, handling two-column layout."""
    page_width = page.rect.width
    mid_x = page_width / 2
    blocks = page.get_text("blocks")
    text_blocks = [b for b in blocks if b[6] == 0]
    if not text_blocks:
        return ""
    left_margin = min(b[0] for b in text_blocks)
    right_margin = max(b[2] for b in text_blocks)
    margin_threshold = (right_margin - left_margin) * 0.1
    full_width, left_col, right_col = [], [], []
    for b in text_blocks:
        bl, br = b[0], b[2]
        spans_left = bl < mid_x - margin_threshold
        spans_right = br > mid_x + margin_threshold
        if spans_left and spans_right:
            full_width.append(b)
        elif spans_left:
            left_col.append(b)
        else:
            right_col.append(b)
    for col in [full_width, left_col, right_col]:
        col.sort(key=lambda b: b[1])
    lines = [b[4].strip() for b in full_width + left_col + right_col if b[4].strip()]
    return "\n\n".join(lines)

def reformat_math_with_llm(raw_text, page_num):
    """Send raw extracted text to gpt-5.1 to reformat math as LaTeX markdown."""
    prompt = (
        f"Convert the following raw text extracted from page {page_num} of an academic paper "
        f"into clean markdown.\n"
        f"Rules:\n"
        f"- Format ALL math: inline with $...$ and block equations with $$...$$ "
        f"(add \\tag{{n}} for numbered equations)\n"
        f"- Preserve section headings using # ## ###\n"
        f"- Remove repeated headers/footers (page numbers, journal name, author line at top)\n"
        f"- Fix broken hyphenated words from PDF column extraction\n"
        f"- Return only the markdown, no commentary\n\n"
        f"Text:\n{raw_text}"
    )
    payload = {
        "model": LLM_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 4096
    }
    req = urllib.request.Request(
        LLM_ENDPOINT,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        result = json.loads(resp.read())
        return result["content"][0]["text"]

def pdf_to_md_with_math(input_path, output_path):
    """Convert PDF to Markdown with math reformatted as LaTeX via gpt-5.1 (text-only)."""
    if not os.path.isfile(input_path):
        print(f"Error: File not found: {input_path}", file=sys.stderr)
        return False
    try:
        doc = fitz.open(input_path)
    except Exception as e:
        print(f"Error: Cannot open PDF: {e}", file=sys.stderr)
        return False
    if doc.is_encrypted:
        doc.close()
        print("Error: PDF is password-protected.", file=sys.stderr)
        return False

    pages_md = []
    total_pages = len(doc)
    for page_num, page in enumerate(doc, 1):
        print(f"  Processing page {page_num}/{total_pages}...", end=" ", flush=True)
        raw_text = extract_page_text_two_col(page)
        if not raw_text.strip():
            print("(empty, skipped)")
            continue
        try:
            md = reformat_math_with_llm(raw_text, page_num)
            pages_md.append(md)
            print("done")
        except Exception as e:
            print(f"LLM error: {e}. Falling back to raw text.")
            pages_md.append(raw_text)
        time.sleep(0.3)

    doc.close()
    content = "\n\n---\n\n".join(pages_md)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content)
    size_kb = os.path.getsize(output_path) / 1024
    print(f"Success: {output_path} ({size_kb:.1f} KB, {total_pages} pages)")
    return True
```

#### PDF to Markdown (basic — no math LLM)

```python
import fitz
import re
import os
import sys

def pdf_to_md(input_path, output_path):
    """Convert a .pdf file to Markdown using pymupdf (fitz)."""
    if not os.path.isfile(input_path):
        print(f"Error: File not found: {input_path}", file=sys.stderr)
        return False

    try:
        doc = fitz.open(input_path)
    except Exception as e:
        print(f"Error: Cannot open PDF (may be corrupted or password-protected): {e}", file=sys.stderr)
        return False

    if doc.is_encrypted:
        doc.close()
        print("Error: PDF is password-protected. Ask the user for the password.", file=sys.stderr)
        return False

    md_parts = []
    total_text_length = 0

    for page_num, page in enumerate(doc, 1):
        page_width = page.rect.width
        mid_x = page_width / 2

        blocks = page.get_text("blocks")
        text_blocks = [b for b in blocks if b[6] == 0]  # type 0 = text

        if not text_blocks:
            continue

        # Detect layout: two-column vs single-column
        # A block is "left-column" if it ends before the midpoint,
        # "right-column" if it starts near or after the midpoint,
        # "full-width" if it spans across the midpoint.
        left_margin = min(b[0] for b in text_blocks)
        right_margin = max(b[2] for b in text_blocks)
        margin_threshold = (right_margin - left_margin) * 0.1

        full_width = []
        left_col = []
        right_col = []

        for b in text_blocks:
            b_left, b_right = b[0], b[2]
            spans_left = b_left < mid_x - margin_threshold
            spans_right = b_right > mid_x + margin_threshold

            if spans_left and spans_right:
                full_width.append(b)
            elif spans_left:
                left_col.append(b)
            else:
                right_col.append(b)

        # Sort each group top-to-bottom
        full_width.sort(key=lambda b: b[1])
        left_col.sort(key=lambda b: b[1])
        right_col.sort(key=lambda b: b[1])

        # Merge in reading order: full-width blocks first, then left, then right
        ordered_blocks = full_width + left_col + right_col

        md_parts.append(f"\n---\n*Page {page_num}*\n")

        for b in ordered_blocks:
            text = b[4].strip()
            if not text:
                continue
            total_text_length += len(text)
            for line in text.split('\n'):
                line = line.strip()
                if not line:
                    continue
                # Detect numbered section headings like "1.2. TITLE" or "3.1 Introduction"
                if re.match(r'^\d+(\.\d+)*\.?\s+[A-Z]', line):
                    md_parts.append(f"\n### {line}\n")
                # Detect ALL-CAPS lines as potential headings
                elif len(line) > 3 and line.isupper() and not line.startswith('('):
                    md_parts.append(f"\n## {line}\n")
                else:
                    md_parts.append(line)
            md_parts.append('')

    doc.close()

    # Check for scanned/image-only PDF
    if total_text_length < 50:
        print(
            "Warning: Very little text extracted. This PDF may be scanned/image-based. "
            "OCR tools such as 'ocrmypdf' or 'pytesseract' would be needed to extract "
            "text from scanned pages.",
            file=sys.stderr
        )
        if total_text_length == 0:
            print("Error: No text content found in PDF.", file=sys.stderr)
            return False

    content = re.sub(r'\n{4,}', '\n\n', '\n'.join(md_parts))
    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(content)
    except OSError as e:
        print(f"Error writing output file: {e}", file=sys.stderr)
        return False

    size_kb = os.path.getsize(output_path) / 1024
    print(f"Success: {output_path} ({size_kb:.1f} KB)")
    return True
```

### 5. Verify the Output

After conversion, perform these checks:

- **File exists and is non-empty**: If the output file is missing or zero bytes, report failure.
- **Show a preview**: Display the first 30 lines of the output to the user so they can confirm quality.
- **Report file size**: Show the size in KB.
- **Spot-check content**: Briefly scan for obvious problems (e.g., excessive garbled characters, no headings detected, suspiciously short output).

### 6. Report Results to the User

Provide a clear summary:

- Output file path (absolute).
- File size.
- Number of pages processed (for PDF).
- Any warnings or limitations encountered.
- For batch conversions, a table summarizing each file's status.

Example output for a single file:

```
Converted: /home/user/docs/report.pdf -> /home/user/docs/report.md (42.3 KB, 15 pages)
```

Example output for batch conversion:

```
| Input file       | Output file       | Status  | Size    |
|------------------|-------------------|---------|---------|
| report.pdf       | report.md         | Success | 42.3 KB |
| notes.docx       | notes.md          | Success | 8.1 KB  |
| scanned.pdf      | scanned.md        | Failed  | (scanned/image-based, no text) |
```

## Edge Cases and Error Handling

| Scenario | Action |
|----------|--------|
| File not found | Report error with the exact path tried. Stop. |
| Unsupported extension (not .docx or .pdf) | Tell the user which formats are supported. Stop. |
| Empty file (0 bytes) | Report that the file is empty. Stop. |
| Password-protected PDF | Detect via `doc.is_encrypted`. Ask user for the password or stop. |
| Scanned/image-based PDF (no extractable text) | Warn the user. Suggest OCR tools (`ocrmypdf`, `pytesseract`). Stop. |
| Very large file (>100 MB) | Warn the user that conversion may take a while before proceeding. |
| Output file already exists | Ask before overwriting, unless user already indicated intent. |
| Dependency installation fails | Report the specific error. Do not attempt conversion. |
| pandoc binary missing | Report that pandoc must be installed system-wide. Provide install command. |
| Corrupted PDF/DOCX | Catch the exception, report a clear error message. Stop. |
| Output directory does not exist | Create it with `os.makedirs(output_dir, exist_ok=True)` or ask the user. |
| Multiple files requested | Process each independently. Report a summary table at the end. |

## Dependencies

| Library  | Python import | Install command                                | Used for  | Notes |
|----------|---------------|------------------------------------------------|-----------|-------|
| pypandoc | `pypandoc`    | `pip install pypandoc --break-system-packages` | DOCX -> MD | Also requires `pandoc` system binary |
| pymupdf  | `fitz`        | `pip install pymupdf --break-system-packages`  | PDF -> MD  | Pure Python, no system deps |

## Limitations

Inform the user of relevant limitations after conversion:

- **PDF math formulas (best quality)**: Use `pdf_to_md_with_vision` — renders each page to JPEG, uploads to `https://storage.quang.io.vn/` (from `/home/qv/projects/bak/storage/`), and uses `gpt-5.1` vision to extract text + LaTeX math. Much more accurate than text extraction.
- **PDF math formulas (text-only fallback)**: `pdf_to_md_with_math` sends pymupdf-extracted text to `gpt-5.1` for LaTeX reformatting. Lower quality — complex formulas that pymupdf garbles may still be imperfect.
- **PDF images**: Images are skipped; only text content is extracted.
- **PDF scanned pages**: Image-only pages produce no text. OCR is required for these.
- **PDF tables**: Tables are extracted as plain text blocks, not as Markdown tables. Complex table layouts may lose structure.
- **PDF two-column heuristic**: Column detection uses page midpoint; unusual layouts (three columns, mixed layouts) may not be handled correctly.
- **DOCX images**: Embedded images are not included in Markdown output.
- **DOCX complex formatting**: Some advanced Word features (e.g., text boxes, SmartArt, embedded objects) may not convert cleanly.

## Tool Usage

- **Use Bash tool** to run Python scripts for conversion and to install dependencies.
- **Use Read tool** to preview the generated Markdown output.
- **Use Glob tool** to find files when the user gives a partial name or directory.
- **Use Bash tool with `ls -lh`** to verify file sizes and existence.
