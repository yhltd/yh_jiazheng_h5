import sqlite3
import os

# 获取当前文件所在目录，确保路径正确
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'db', 'yh_jxc_easyH5.db')

def fix_configs():
    if not os.path.exists(DB_PATH):
        print(f"Error: Database not found at {DB_PATH}")
        return

    # 目标配置项
    targets = {
        'alipay_return_url': 'https://yhocn.cn/api/payments/pay_success',
        'alipay_notify_url': 'https://yhocn.cn/api/payments/alipay_notify',
        'wechat_notify_url': 'https://yhocn.cn/api/payments/wechat_notify'
    }

    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()

        print("Starting database configuration update...")

        for key, value in targets.items():
            # 检查是否存在
            row = cursor.execute('SELECT value FROM System_Config WHERE key = ?', (key,)).fetchone()
            if row:
                if row[0] == value:
                    print(f"✅ {key} is already correct: {value}")
                else:
                    print(f"🔄 Updating {key}: {row[0]} -> {value}")
                    cursor.execute('UPDATE System_Config SET value = ? WHERE key = ?', (value, key))
            else:
                print(f"➕ Inserting missing config {key}: {value}")
                cursor.execute('INSERT INTO System_Config (key, value) VALUES (?, ?)', (key, value))

        conn.commit()
        conn.close()
        print("\n🎉 All configurations have been successfully updated!")
        print("Now, when users finish payment, they will be routed to the Flask API instead of a static HTML file, which eliminates the 404 error.")

    except Exception as e:
        print(f"❌ An error occurred: {str(e)}")

if __name__ == '__main__':
    fix_configs()
