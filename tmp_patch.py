import re

path = r'c:\Users\Admin\Documents\dev\bidding\src\services\datasheet_pdf_export.py'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

target = """    def _resolve_insert_font(
        self,
        doc: fitz.Document,
        page: fitz.Page,
        font_name: str,
    ) -> str:
        \"\"\"Return a Base-14 font name usable by Page.insert_text.

        Maps detected font families to their closest Base-14 equivalent.
        \"\"\"
        if not font_name:
            return "helv\""""

replacement = """    def _resolve_insert_font(
        self,
        doc: fitz.Document,
        page: fitz.Page,
        font_name: str,
    ) -> str:
        \"\"\"Return a Base-14 font name usable by Page.insert_text.

        Maps detected font families to their closest Base-14 equivalent.
        \"\"\"
        if not font_name:
            return "helv"

        registered_font = _try_register_matching_embedded_font(doc, page, font_name)
        if registered_font:
            return registered_font"""

if target in content:
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content.replace(target, replacement))
    print('SUCCESS')
else:
    print('FAILED')
