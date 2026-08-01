import sqlite3
import os

DB_PATH = r'D:\yh_soft\yh_jiazheng_h5\code\db\yh_jxc_easyH5.db'
LOG_PATH = r'D:\yh_soft\yh_jiazheng_h5\xinxi.txt'

def force_bind_visible_order():
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # 1. 寻找一个确实存在的订单 (从 91-95 中随便挑一个)
        order = cursor.execute('SELECT id FROM Orders ORDER BY id DESC LIMIT 1').fetchone()
        if not order:
            print("No orders found.")
            return
        order_id = order['id']

        # 2. 寻找一个可用的优惠券记录
        uc = cursor.execute('SELECT id FROM User_Coupons WHERE status = "unused" LIMIT 1').fetchone()
        if not uc:
            # 如果没有 unused，就随便找一个
            uc = cursor.execute('SELECT id FROM User_Coupons LIMIT 1').fetchone()

        if not uc:
            print("No coupons found in User_Coupons.")
            return

        # 3. 确保该订单有对应的 Payment 记录，如果没有则创建一个
        payment = cursor.execute('SELECT id FROM Payments WHERE order_id = ?', (order_id,)).fetchone()
        if payment:
            payment_id = payment['id']
            cursor.execute('UPDATE Payments SET coupon_id = ? WHERE id = ?', (uc['id'], payment_id))
        else:
            # 创建一个新的 Payment 记录
            cursor.execute('''
                INSERT INTO Payments (order_id, transaction_id, amount, payment_method, status, created_at, coupon_id)
                VALUES (?, ?, ?, 'mock', 'completed', ?, ?)
            ''', (order_id, f"TEST_{order_id}", 100.0, '2026-08-01 10:00:00', uc['id']))
            payment_id = cursor.lastrowid

        # 4. 将券标记为已使用
        cursor.execute('UPDATE User_Coupons SET status = "used", used_at = datetime("now") WHERE id = ?', (uc['id'],))

        conn.commit()

        msg = f"SUCCESS: Bound Coupon {uc['id']} to Order {order_id} via Payment {payment_id}.\n"
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(msg)

        print(f"Done! Please check Order ID: {order_id} in Admin Panel.")
        conn.close()

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    force_bind_visible_order()
