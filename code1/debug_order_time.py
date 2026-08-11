import sqlite3
DB_PATH = r'D:\yh_soft\yh_jiazheng_h5\code\db\yh_jxc_easyH5.db'
conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
order = conn.execute('SELECT created_at, completed_at, status FROM Orders WHERE id = 85').fetchone()
print(f"Order 85 - Created: {order['created_at']}, Completed: {order['completed_at']}, Status: {order['status']}")
conn.close()
