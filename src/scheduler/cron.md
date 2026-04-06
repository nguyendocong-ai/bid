# Thiết Lập Cron

Chạy mỗi ngày một lần lúc 02:30 theo giờ local của server:

```cron
30 2 * * * cd /home/docon/projects/find_products && /usr/bin/env bash -lc 'python -m src.main >> logs/crawler.log 2>&1'
```

Thiết lập đề xuất:

1. Tạo thư mục log:

```bash
mkdir -p /home/docon/projects/find_products/logs
```

2. Mở crontab:

```bash
crontab -e
```

3. Dán dòng cron ở trên vào và lưu lại.
