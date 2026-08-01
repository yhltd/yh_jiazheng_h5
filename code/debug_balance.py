import sqlite3
import os

DB_PATH = r'D:\yh_soft\yh_jiazheng_h5\code\db\yh_jxc_easyH5.db'

def analyze_balance(username):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        user = conn.execute('SELECT id FROM Users WHERE username = ?', (username,)).fetchone()
        if not user:
            print(f"User {username} not found")
            return
        user_id = user['id']

        # 1. 检查 Staff_Profiles 静态余额
        profile = conn.execute('SELECT balance FROM Staff_Profiles WHERE user_id = ?', (user_id,)).fetchone()
        print(f"--- Static Balance in Staff_Profiles ---")
        print(f"Balance: {profile['balance'] if profile else 'N/A'}")

        # 2. 检查所有与该服务员相关的订单 (包括逻辑删除的)
        print(f"\n--- All Orders for {username} ---")
        orders = conn.execute('''
            SELECT o.id, o.total_price, o.status, o.is_staff_deleted, s.category
            FROM Orders o
            JOIN Services s ON o.service_id = s.id
            WHERE o.staff_id = ?
        ''', (user_id,)).fetchall()
        
        total_comm = 0
        for o in orders:
            # 模拟 calculate_commission 逻辑 (简化版，因为不知道具体 config)
            # 实际逻辑是: 类别配置 > 全局配置 > 0.8
            # 这里先列出所有订单，看看有没有能凑成 34.50 的
            print(f"Order ID: {o['id']}, Price: {o['total_price']}, Status: {o['status']}, Deleted: {o['is_staff_deleted']}, Cat: {o['category']}")
            
        # 3. 检查结算记录 (Staff_Settlements)
        print(f"\n--- Settlement Records ---")
        settlements = conn.execute('SELECT amount, settled_at FROM Staff_Settlements WHERE user_id = ?', (user_id,)).fetchall()
        for s in settlements:
            print(f"Amount: {s['amount']}, Date: {s['settled_at']}")

    except Exception as e:
        print(f"Error: {e}")
    finally:
        conn.close()

analyze_balance('staff002')
