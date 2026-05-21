from pdf2docx import Converter

pdf_file = 'DH-SD49425XB-HNR-AH_Datasheet.pdf'
docx_file = 'DH-SD49425XB-HNR-AH_Datasheet.docx'

# convert pdf to docx
try:
    cv = Converter(pdf_file)
    cv.convert(docx_file)      # all pages by default
    cv.close()
    print("OK")
except Exception as e:
    print(e)