import sqlite3
import os

# 获取当前目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'db', 'yh_jxc_easyH5.db')

def migrate():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    print("Starting migration to Housekeeping System...")

    try:
        # 1. 用户表 (Users) - 扩展角色和字段
        # 角色: customer (客户), staff (服务员), admin (管理员)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS Users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                role TEXT NOT NULL,
                phone TEXT,
                address TEXT,
                rating REAL DEFAULT 5.0,
                expiry_date TEXT,
                company_id INTEGER
            )
        ''')

        # 2. 服务项表 (Services)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS Services (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL, -- 如: 家庭保洁, 保姆月嫂, 家电清洗
                name TEXT NOT NULL,
                price REAL NOT NULL,
                description TEXT,
                duration TEXT
            )
        ''')

        # 3. 服务员档案表 (Staff_Profiles)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS Staff_Profiles (
                user_id INTEGER PRIMARY KEY,
                skills TEXT, -- 技能标签，逗号分隔
                certs TEXT,  -- 证书信息
                health_cert TEXT, -- 健康证状态
                status TEXT DEFAULT '空闲', -- 空闲, 忙碌, 休假
                balance REAL DEFAULT 0.0,
                FOREIGN KEY (user_id) REFERENCES Users(id)
            )
        ''')

        # 4. 订单表 (Orders)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS Orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER,
                staff_id INTEGER,
                service_id INTEGER,
                status TEXT DEFAULT '待接单', -- 待接单, 服务中, 已完成, 已取消
                appointment_time TEXT,
                total_price REAL,
                photo_before TEXT,
                photo_after TEXT,
                created_at TEXT,
                completed_at TEXT,
                FOREIGN KEY (customer_id) REFERENCES Users(id),
                FOREIGN KEY (staff_id) REFERENCES Users(id),
                FOREIGN KEY (service_id) REFERENCES Services(id)
            )
        ''')

        # 5. 评价表 (Reviews)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS Reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER,
                customer_id INTEGER,
                staff_id INTEGER,
                score INTEGER,
                comment TEXT,
                created_at TEXT,
                FOREIGN KEY (order_id) REFERENCES Orders(id),
                FOREIGN KEY (customer_id) REFERENCES Users(id),
                FOREIGN KEY (staff_id) REFERENCES Users(id)
            )
        ''')

        # 6. 系统设置表 (保留原有的)
        cursor.execute('CREATE TABLE IF NOT EXISTS SystemSettings (key TEXT PRIMARY KEY, value TEXT)')
        cursor.execute('INSERT OR IGNORE INTO SystemSettings (key, value) VALUES (?, ?)', ('system_name', 'YH家政管理系统'))
        cursor.execute('INSERT OR IGNORE INTO SystemSettings (key, value) VALUES (?, ?)', ('contact_wechat', '1623005800'))

        # --- 插入基础测试数据 ---
        # 默认管理员
        cursor.execute('INSERT OR IGNORE INTO Users (username, password, role, company_id) VALUES (?, ?, ?, ?)',
                       ('admin', 'admin123', 'admin', 1))

        # 默认服务员
        cursor.execute('INSERT OR IGNORE INTO Users (username, password, role, company_id) VALUES (?, ?, ?, ?)',
                       ('staff01', 'staff123', 'staff', 1))
        cursor.execute('INSERT OR IGNORE INTO Staff_Profiles (user_id, skills, status) VALUES (?, ?, ?)',
                       (2, '家庭保洁,家电清洗', '空闲'))

        # 默认客户
        cursor.execute('INSERT OR IGNORE INTO Users (username, password, role, company_id) VALUES (?, ?, ?, ?)',
                       ('user01', 'user123', 'customer', 1))

        # 基础服务项
        services = [
            ('家庭保洁', '标准保洁', 50.0, '包含地面清洁、除尘', '2小时'),
            ('家庭保洁', '深度保洁', 120.0, '全屋深度除垢', '5小时'),
            ('家电清洗', '空调清洗', 80.0, '单台挂机清洗', '1小时'),
            ('保姆月嫂', '月嫂服务', 5000.0, '专业产后护理', '26天'),
        ]
        cursor.executemany('INSERT OR IGNORE INTO Services (category, name, price, description, duration) VALUES (?, ?, ?, ?, ?)', services)

        conn.commit()
        print("Migration completed successfully!")

    except Exception as e:
        print(f"Migration failed: {e}")
    finally:
        conn.close()

if __name__ == '__main__':
    migrate()
