import sqlite3
import os

DB_PATH = r'D:\yh_soft\yh_jiazheng_h5\code\db\yh_jxc_easyH5.db'

def debug_commission():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    
    # 1. 获取订单 85 的详细信息
    order = conn.execute('SELECT * FROM Orders WHERE id = 85').fetchone()
    if not order:
        print("Order 85 not found")
        return
    
    service_id = order['service_id']
    price = order['total_price']
    
    # 2. 获取该服务类别的名称
    service = conn.execute('SELECT category, name FROM Services WHERE id = ?', (service_id,)).fetchone()
    category = service['category'] if service else "Unknown"
    
    print(f"Order 85: Price={price}, Category={category}")
    
    # 3. 检查所有佣金配置
    print("\n--- Commission Configs ---")
    configs = conn.execute('SELECT key, value FROM System_Config WHERE key LIKE "commission_rate%"').fetchall()
    for c in configs:
        print(f"{c['key']}: {c['value']}")
    
    conn.close()

debug_commission()
