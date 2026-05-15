import docx
doc = docx.Document()
doc.add_heading('Camera X123 Datasheet', 0)
doc.add_paragraph('Brand: LocalBrand')
doc.add_paragraph('Type: Camera')
doc.add_paragraph('Resolution: 4K (3840x2160)')
doc.add_paragraph('FPS: 60')
doc.save('tmp/test_catalog/camera_x123.docx')
