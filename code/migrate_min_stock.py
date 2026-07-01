import sqlite3
DB_PATH = r'D:\yh_soft\yh_jxc_easyH5\code\db\yh_jxc_easyH5.db'
def migrate():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute('ALTER TABLE Products ADD COLUMN MinimumStock REAL')
        print("Added MinimumStock column successfully.")
    except sqlite3.OperationalError:
        print("MinimumStock column already exists.")
    conn.commit()
    conn.close()
if __name__ == '__main__':
    migrate()
