
import sqlite3
import os

DB_PATH = 'D:/yh_soft/yh_jiazheng_h5/code/db/yh_jxc_easyH5.db'

def cleanup():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    try:
        # 1. 删除 Staff_Profiles 中对应的记录
        cursor.execute("DELETE FROM Staff_Profiles WHERE user_id = 12")
        print("Deleted Staff_Profile for ID 12")

        # 2. 删除 Users 表中重复且角色为 staff 的 user01
        cursor.execute("DELETE FROM Users WHERE id = 12")
        print("Deleted User ID 12 (the duplicate user01 with role staff)")

        conn.commit()
        print("Database cleanup successful.")
    except Exception as e:
        print(f"Error during cleanup: {e}")
    finally:
        conn.close()

if __name__ == '__main__':
    cleanup()
