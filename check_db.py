import sqlite3
import sys

def check_db(path):
    print(f"\n=== {path} ===")
    conn = sqlite3.connect(path)
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = cursor.fetchall()
    print(f"Tables: {[t[0] for t in tables]}")
    for t in tables:
        cursor.execute(f"SELECT COUNT(*) FROM [{t[0]}]")
        print(f"  {t[0]}: {cursor.fetchone()[0]} rows")
    conn.close()

check_db(r"C:\Users\Admin\tbmt_hardware.db")
check_db(r"C:\Users\Admin\Documents\dev\bidding\tbmt_hardware.db")
