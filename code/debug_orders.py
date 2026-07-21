import sqlite3
import os

# 数据库路径
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'db', 'yh_jxc_easyH5.db')

def debug_db():
    print(f"正在检查数据库: {DB_PATH}")
    if not os.path.exists(DB_PATH):
        print("错误: 数据库文件不存在！")
        return

    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # 1. 检查 Orders 表总数
        cursor.execute('SELECT count(*) as total FROM Orders')
        total = cursor.fetchone()['total']
        print(f"\n[1] Orders 表总记录数: {total}")

        if total == 0:
            print("警告: Orders 表中没有任何数据！")
        else:
            # 2. 检查前 5 条数据
            print("\n[2] 订单表前 5 条样本数据:")
            cursor.execute('SELECT * FROM Orders LIMIT 5')
            rows = cursor.fetchall()
            for i, row in enumerate(rows):
                print(f"记录 {i+1}: {dict(row)}")

        # 3. 检查 Services 表总数 (验证 JOIN 依赖)
        cursor.execute('SELECT count(*) as total FROM Services')
        s_total = cursor.fetchone()['total']
        print(f"\n[3] Services 表总记录数: {s_total}")

        conn.close()
    except Exception as e:
        print(f"发生错误: {e}")

if __name__ == '__main__':
    debug_db()
