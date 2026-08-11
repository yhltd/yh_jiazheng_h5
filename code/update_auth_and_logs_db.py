import sqlite3
import os

DB_PATH = 'D:/yh_soft/yh_jiazheng_h5/code/db/yh_jxc_easyH5.db'

def update_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    try:
        # 1. Create Audit_Logs table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS Audit_Logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admin_id INTEGER,
                action TEXT,
                target_id INTEGER,
                target_type TEXT,
                old_value TEXT,
                new_value TEXT,
                details TEXT,
                created_at TEXT,
                FOREIGN KEY (admin_id) REFERENCES Users(id)
            )
        ''')
        print("[SUCCESS] Audit_Logs table created or already exists.")
        
        # 2. Add reject_reason to Staff_Profiles
        cursor.execute("PRAGMA table_info(Staff_Profiles)")
        columns = [row[1] for row in cursor.fetchall()]
        if 'reject_reason' not in columns:
            cursor.execute('ALTER TABLE Staff_Profiles ADD COLUMN reject_reason TEXT')
            print("[SUCCESS] Column 'reject_reason' added to Staff_Profiles.")
        else:
            print("[INFO] Column 'reject_reason' already exists in Staff_Profiles.")
            
        conn.commit()
    except Exception as e:
        print(f"[ERROR] Database update failed: {e}")
    finally:
        conn.close()

if __name__ == '__main__':
    update_db()
