import sqlite3
import os

DB_PATH = r'D:\yh_soft\yh_jiazheng_h5\code\db\yh_jxc_easyH5.db'

def fix():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        # 1. 强制将 staff002 余额设为 0
        user = conn.execute('SELECT id FROM Users WHERE username = "staff002"').fetchone()
        if user:
            uid = user['id']
            conn.execute('UPDATE Staff_Profiles SET balance = 0 WHERE user_id = ?', (uid,))
            print(f"Reset staff002 balance to 0")

        # 2. 彻底删除订单 85，防止其再次触发完工或导致逻辑混乱
        conn.execute('DELETE FROM Orders WHERE id = 85')
        conn.execute('DELETE FROM Payments WHERE order_id = 85')
        print(f"Deleted Order 85 and its payments")

        conn.commit()
    except Exception as e:
        print(f"Error: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    # 修正 DB_PATH 变量名错误
    import sys
    # 重新定义正确的路径
    db_path = r'D:\yh_soft\yh_jiazheng_h5\code\db\yh_jxc_easyH5.db'
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    user = conn.execute('SELECT id FROM Users WHERE username = "staff002"').fetchone()
    if user:
        uid = user['id']
        conn.execute('UPDATE Staff_Profiles SET balance = 0 WHERE user_id = ?', (uid,))
        conn.execute('DELETE FROM Orders WHERE id = 85')
        conn.execute('DELETE FROM Payments WHERE order_id = 85')
        conn.commit()
        print("Successfully reset balance and deleted Order 85")
    conn.close()
