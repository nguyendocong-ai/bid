# Cron Setup

Run once daily at 02:30 local server time:

```cron
30 2 * * * cd /home/docon/projects/find_products && /usr/bin/env bash -lc 'python -m src.main >> logs/crawler.log 2>&1'
```

Recommended setup:

1. Create log directory:

```bash
mkdir -p /home/docon/projects/find_products/logs
```

2. Install crontab:

```bash
crontab -e
```

3. Paste the cron line above and save.
