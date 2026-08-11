import sqlite3
import os

DB_PATH = r'D:\yh_soft\yh_jiazheng_h5\code\db\yh_jxc_easyH5.db'
LOG_PATH = r'D:\yh_soft\yh_jiazheng_h5\xinxi.txt'

def test_coupon_visibility():
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # 1. 寻找一个可用的优惠券领取记录 (unused)
        uc = cursor.execute('SELECT id, coupon_id FROM User_Coupons WHERE status = "unused" LIMIT 1').fetchone()
        if not uc:
            with open(LOG_PATH, 'a', encoding='utf-8') as f:
                f.write("TEST FAILED: No unused coupons found in User_Coupons table.\n")
            print("No unused coupons found.")
            return

        # 2. 寻找一个支付记录
        payment = cursor.execute('SELECT id, order_id, transaction_id FROM Payments LIMIT 1').fetchone()
        if not payment:
            with open(LOG_PATH, 'a', encoding='utf-8') as f:
                f.write("TEST FAILED: No payments found in Payments table.\n")
            print("No payments found.")
            return

        # 3. 强制写入关联关系
        # 将 User_Coupons 的 ID 写入 Payments.coupon_id
        cursor.execute('UPDATE Payments SET coupon_id = ? WHERE id = ?', (uc['id'], payment['id']))

        # 为了完整性，将该券标记为已使用
        cursor.execute('UPDATE User_Coupons SET status = "used", used_at = datetime("now") WHERE id = ?', (uc['id'],))

        conn.commit()

        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(f"TEST SUCCESS: Bound User_Coupon ID {uc['id']} to Payment ID {payment['id']} (Order ID {payment['order_id']}).\n")
            f.write(f"Now check Admin Panel for Order ID {payment['order_id']} to see if coupon code appears.\n")

        print(f"Successfully bound Coupon {uc['id']} to Payment {payment['id']}. Please check Order {payment['order_id']} in Admin Panel.")
        conn.close()

    except Exception as e:
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(f"TEST ERROR: {str(e)}\n")
        print(f"Error: {e}")

if __name__ == "__main__":
    test_coupon_visibility()
