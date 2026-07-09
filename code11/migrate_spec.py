import sqlite3

DB_PATH = r'D:\yh_soft\yh_jxc_easyH5\code\db\yh_jxc_easyH5.db'

def migrate():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # 为 Transactions 表添加规格列
    try:
        cursor.execute('ALTER TABLE Transactions ADD COLUMN Specification TEXT')
        print("Added Specification column to Transactions table.")
    except sqlite3.OperationalError:
        print("Specification column already exists in Transactions table.")
        
    # 为 Products 表添加规格列 (虽然目前主要是Transactions记录规格，但产品表建议也加上)
    try:
        cursor.execute('ALTER TABLE Products ADD COLUMN Specification TEXT')
        print("Added Specification column to Products table.")
    except sqlite3.OperationalError:
        print("Specification column already exists in Products table.")
        
    conn.commit()
    conn.close()

if __name__ == '__main__':
    migrate()
