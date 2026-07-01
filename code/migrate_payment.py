import sqlite3
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'db', 'yh_jxc_easyH5.db')

def migrate_payment():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    print("Upgrading database for payment integration...")

    try:
        # 1. 创建支付流水表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS Payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER,
                transaction_id TEXT UNIQUE, -- 支付平台流水号
                amount REAL,
                payment_method TEXT, -- wechat, alipay, mock
                status TEXT DEFAULT 'pending', -- pending, completed, failed, refunded
                created_at TEXT,
                updated_at TEXT,
                FOREIGN KEY (order_id) REFERENCES Orders(id)
            )
        ''')

        # 2. 修改 Orders 表状态 (虽然 SQLite 不支持直接修改字段，但我们可以确保逻辑兼容)
        # 我们在代码逻辑中将订单状态扩展为: 待支付 -> 已支付(待接单) -> 服务中 -> 已完成

        conn.commit()
        print("Payment database migration completed successfully!")
    except Exception as e:
        print(f"Migration failed: {e}")
    finally:
        conn.close()

if __name__ == '__main__':
    migrate_payment()
