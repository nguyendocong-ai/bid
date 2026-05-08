import re
import sys

def process_markdown(input_file, output_file):
    with open(input_file, 'r', encoding='utf-8') as f:
        content = f.read()

    # 1. Nối các bảng bị ngắt trang (Merge split tables)
    # Tìm kiếm các mẫu: 
    # \n\n---\n\n| TT | Tên hàng hóa/dịch vụ | Yêu cầu kỹ thuật |\n|---|---|---|\n
    table_divider_pattern = re.compile(
        r'\n\n---\n\n\| TT \| Tên hàng hóa/dịch vụ \| Yêu cầu kỹ thuật \|\n\|---\|---\|---\|\n'
    )
    # Xoá các tiêu đề lặp lại, chỉ để lại 1 dòng xuống dòng để nối tiếp các hàng của bảng
    content = table_divider_pattern.sub('\n', content)

    # 2. Xử lý các thẻ <br> ngắt dòng sai chỗ trong bảng
    # Nếu sau <br> là một dấu gạch ngang (-) hoặc cộng (+) thì giữ nguyên vì đó là bullet point mới
    # Nếu sau <br> là chữ cái bình thường thì thay bằng khoảng trắng để nối câu
    def fix_br(match):
        next_char = match.group(1)
        if next_char in ['-', '+', '*']:
            return '<br>' + next_char
        else:
            return ' ' + next_char

    # Tìm <br> theo sau là các ký tự (có thể có khoảng trắng ở giữa)
    content = re.sub(r'<br>\s*(.)', fix_br, content)
    
    # 3. Xử lý khoảng trắng thừa (ví dụ dính chữ: Smart Tivi Kích cỡ)
    # Tạm thời chỉ xử lý <br> để an toàn, tránh ảnh hưởng đến định dạng khác.

    # 4. Nối các câu bị ngắt dòng bằng dấu \n bên ngoài bảng
    # Nếu một dòng bắt đầu bằng chữ thường (không phải in hoa, không phải bullet point)
    # và dòng trước đó không kết thúc bằng dấu câu (. : ; ! ?)
    # (Đoạn này cần cẩn thận vì có thể làm hỏng format, nên tạm thời dùng Regex đơn giản)
    lines = content.split('\n')
    new_lines = []
    for line in lines:
        if new_lines and len(line) > 0 and line[0].islower() and new_lines[-1].strip() and new_lines[-1].strip()[-1] not in ['.', ':', ';', '!', '?']:
            # Nối với dòng trước
            new_lines[-1] = new_lines[-1] + ' ' + line.strip()
        else:
            new_lines.append(line)
            
    content = '\n'.join(new_lines)

    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(content)
        
    print(f"✅ Đã xử lý xong. Lưu kết quả tại: {output_file}")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python postprocess_markdown.py <input.md> <output.md>")
        sys.exit(1)
    process_markdown(sys.argv[1], sys.argv[2])
