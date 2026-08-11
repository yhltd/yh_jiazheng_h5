import sqlite3
import os

DB_PATH = r'D:\yh_soft\yh_jiazheng_h5\code\db\yh_jxc_easyH5.db'

def reset_staff_balance(username):
    if not os.path.exists(DB_PATH):
        print(f"Error: Database not found at {DB_PATH}")
        return

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        # 1. 查找用户ID
        user = conn.execute('SELECT id FROM Users WHERE username = ?', (username,)).fetchone()
        if not user:
            print(f"Error: User {username} not found")
            return

        user_id = user['id']
        
        # 2. 查看当前余额
        profile = conn.execute('SELECT balance FROM Staff_Profiles WHERE user_id = ?', (user_id,)).fetchone()
        if not profile:
            print(f"Error: No profile found for user {username}")
            return
        
        old_balance = profile['balance']
        print(f"Current balance for {username}: {old_balance}")

        # 3. 将余额重置为 0
        conn.execute('UPDATE Staff_Profiles SET balance = 0 WHERE user_id = ?', (user_id,))
        conn.commit()
        print(f"Successfully reset balance for {username} to 0.0")

    except Exception as e:
        print(f"An error occurred: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    reset_staff_balance('staff002')
