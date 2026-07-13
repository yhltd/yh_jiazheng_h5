import sqlite3
import os

# 获取当前文件所在目录，确保路径正确
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'db', 'yh_jxc_easyH5.db')
# 兼容可能的名称差异
if not os.path.exists(DB_PATH):
    DB_PATH = os.path.join(BASE_DIR, 'db', 'yh_jxc_easyH5.db')

def fix_rsa_keys():
    if not os.path.exists(DB_PATH):
        print(f"Error: Database not found at {DB_PATH}")
        return

    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()

        # 1. 修复私钥
        private_key = conn.execute('SELECT value FROM System_Config WHERE key = "alipay_private_key"').fetchone()
        if private_key:
            val = private_key[0]
            if 'BEGIN' not in val:
                print("Formatting private key...")
                # 转换为标准的 PKCS#1 PEM 格式 (每 64 字符换行)
                wrapped = "\n".join([val[i:i+64] for i in range(0, len(val), 64)])
                formatted_private = f"-----BEGIN RSA PRIVATE KEY-----\n{wrapped}\n-----END RSA PRIVATE KEY-----"
                conn.execute('UPDATE System_Config SET value = ? WHERE key = "alipay_private_key"', (formatted_private,))
            else:
                print("Private key already has PEM headers.")

        # 2. 修复公钥
        public_key = conn.execute('SELECT value FROM System_Config WHERE key = "alipay_public_key"').fetchone()
        if public_key:
            val = public_key[0]
            if 'BEGIN' not in val:
                print("Formatting public key...")
                wrapped = "\n".join([val[i:i+64] for i in range(0, len(val), 64)])
                formatted_public = f"-----BEGIN PUBLIC KEY-----\n{wrapped}\n-----END PUBLIC KEY-----"
                conn.execute('UPDATE System_Config SET value = ? WHERE key = "alipay_public_key"', (formatted_public,))
            else:
                print("Public key already has PEM headers.")

        conn.commit()
        conn.close()
        print("\n🎉 RSA Keys have been successfully formatted to PEM standard!")
        print("Now the Alipay SDK will be able to verify signatures, and order statuses will update automatically.")

    except Exception as e:
        print(f"❌ An error occurred: {str(e)}")

if __name__ == '__main__':
    fix_rsa_keys()
