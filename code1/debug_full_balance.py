import sqlite3
import os

DB_PATH = r'D:\yh_soft\yh_jiazheng_h5\code\db\yh_jxc_easyH5.db'

def debug():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    
    # 1. 获取 staff002 的 ID
    user = conn.execute('SELECT id FROM Users WHERE username = "staff002"').fetchone()
    if not user:
        print("User not found")
        return
    uid = user['id']

    # 2. 获取当前余额
    profile = conn.execute('SELECT balance FROM Staff_Profiles WHERE user_id = ?', (uid,)).fetchone()
    print(f"Current Balance in DB: {profile['balance']}")

    # 3. 检查所有订单
    print("\n--- Order List ---")
    orders = conn.execute('''
        SELECT o.id, o.total_price, o.status, s.category 
        FROM Orders o 
        JOIN Services s ON o.service_id = s.id 
        WHERE o.staff_id = ?
    ''', (uid,)).fetchall()
    
    for o in orders:
        print(f"ID: {o['id']}, Price: {o['total_price']}, Status: {o['status']}, Cat: {o['category']}")

    # 4. 检查系统配置中的佣金率
    print("\n--- Commission Rates ---")
    configs = conn.execute('SELECT key, value FROM System_Config WHERE key LIKE "commission_rate%"').fetchall()
    for c in configs:
        print(f"{c['key']}: {c['value']}")

    conn.close()

debug()
