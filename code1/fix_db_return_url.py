import sqlite3
import os

# 获取当前文件所在目录，确保路径正确
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'db', 'yh_jxc_easyH5.db')

def fix_return_url():
    if not os.path.exists(DB_PATH):
        print(f"Error: Database not found at {DB_PATH}")
        return

    # 将导致 404 的静态 HTML 路径改为 Flask API 路径
    target_key = 'alipay_return_url'
    correct_value = 'https://yhocn.cn/api/payments/pay_success'

    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()

        # 检查当前值
        row = conn.execute('SELECT value FROM System_Config WHERE key = ?', (target_key,)).fetchone()

        if row:
            current_val = row[0]
            if current_val == correct_value:
                print(f"✅ {target_key} is already correct: {correct_value}")
            else:
                print(f"🔄 Updating {target_key}: {current_val} -> {correct_value}")
                conn.execute('UPDATE System_Config SET value = ? WHERE key = ?', (correct_value, target_key))
        else:
            print(f"➕ Inserting missing config {target_key}: {correct_value}")
            conn.execute('INSERT INTO System_Config (key, value) VALUES (?, ?)', (target_key, correct_value))

        conn.commit()
        conn.close()
        print("\n🎉 Local database updated successfully!")
        print("After you copy the 'db' folder to the server, the Alipay return URL will be correct.")

    except Exception as e:
        print(f"❌ An error occurred: {str(e)}")

if __name__ == '__main__':
    fix_return_url()
