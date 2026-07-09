import sqlite3

DB_PATH = r'D:\yh_soft\yh_jxc_easyH5\code\db\yh_jxc_easyH5.db'

def migrate():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    try:
        # 1. 创建 Companies 表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS Companies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                status INTEGER DEFAULT 1
            )
        ''')

        # 2. 创建 Users 表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS Users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_id INTEGER,
                username TEXT NOT NULL,
                password TEXT NOT NULL,
                role TEXT DEFAULT 'user',
                FOREIGN KEY (company_id) REFERENCES Companies(id)
            )
        ''')

        # 3. 为 Products 表添加 company_id
        cursor.execute("PRAGMA table_info(Products)")
        cols = [col[1] for col in cursor.fetchall()]
        if 'company_id' not in cols:
            # SQLite 不支持直接给列加 NOT NULL 且没有默认值
            cursor.execute("ALTER TABLE Products ADD COLUMN company_id INTEGER")

        # 4. 为 Transactions 表添加 company_id
        cursor.execute("PRAGMA table_info(Transactions)")
        cols = [col[1] for col in cursor.fetchall()]
        if 'company_id' not in cols:
            cursor.execute("ALTER TABLE Transactions ADD COLUMN company_id INTEGER")

        # 5. 处理存量数据：创建默认公司并关联
        cursor.execute("INSERT OR IGNORE INTO Companies (id, name) VALUES (1, '默认公司')")
        
        cursor.execute("UPDATE Products SET company_id = 1 WHERE company_id IS NULL")
        cursor.execute("UPDATE Transactions SET company_id = 1 WHERE company_id IS NULL")
        
        # 6. 创建超级管理员账号 (admin / admin123) 属于默认公司
        cursor.execute("INSERT OR IGNORE INTO Users (username, password, company_id, role) VALUES ('admin', 'admin123', 1, 'superadmin')")

        conn.commit()
        print("Database migration successful!")

    except Exception as e:
        print(f"Migration error: {e}")
        conn.rollback()
    finally:
        conn.close()

if __name__ == "__main__":
    migrate()
