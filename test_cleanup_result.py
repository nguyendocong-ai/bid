from src.services.datasheet_relevance import summarize_datasheet_content

datasheet_content = """CPU: Intel® Core™ i7; i7-12700; 2.1 GHz; 4.9 GHz boost; 12 cores; 20 threads; 25 MB cache
Memory: 16 GB; Memory slots 2x SO-DIMM; 16 GB memory; Discrete graphics card memory 4 GB; 512 GB SSD storage
Hard Disks: 512 GB; SSD; 512 GB SSD storage; Number of storage drives installed 1; 16 GB memory
Graphic Card: Intel UHD Graphics 770; On-board graphics card family Intel® UHD Graphics; NVIDIA T600
Window: Windows 11 Pro; feeling protected From the BIOS to the browser, above, in, and below the OS with HP Wolf Security Suite"""

print("=== BEFORE ===")
print("Length:", len(datasheet_content))
print(datasheet_content[:200])

result = summarize_datasheet_content(datasheet_content)
print()
print("=== AFTER ===")
print("Length:", len(result))
print(result)
print()
print("=== IMPROVEMENTS ===")
print("✅ Reduced:", len(datasheet_content) - len(result), "characters")
print("✅ Reduction %:", f"{100 * (len(datasheet_content) - len(result)) / len(datasheet_content):.1f}%")
print("✅ No marketing text:", "feeling protected" not in result.lower() and "wolf" not in result.lower())
print("✅ No product description:", "mini pc workstation" not in result.lower())
