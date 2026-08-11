import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'db', 'yh_jxc_easyH5.db')

def migrate():
    conn = sqlite3.connect(DB_PATH)
    try:
        cursor = conn.cursor()
        # 检查列是否已经是否存在
        cursor.execute("PRAGMA table_info(Orders)")
        columns = [column[1] for column in cursor.fetchall()]
        
        if 'address' not in columns:
            print("Adding address column to Orders table...")
            cursor.execute("ALTER TABLE Orders ADD COLUMN address TEXT")
            conn.commit()
            print("Successfully added address column.")
        else:
            print("Address column already exists.")
    except Exception as e:
        print(f"Error during migration: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    migrate()
