import sqlite3
import os

# 数据库路径
DB_PATH = r'D:\yh_soft\yh_jiazheng_h5\code\db\yh_jxc_easyH5.db'

def debug_coupons():
    if not os.path.exists(DB_PATH):
        print(f"Error: Database file not found at {DB_PATH}")
        return

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    print("--- 1. 检查最近 5 个订单及其支付关联 ---")
    try:
        # 查询订单、支付记录以及优惠券的关联情况
        query = """
        SELECT
            o.id as order_id,
            o.order_no,
            p.id as payment_id,
            p.coupon_id as payment_coupon_id,
            c.id as coupon_id,
            c.coupon_code
        FROM Orders o
        LEFT JOIN Payments p ON o.id = p.order_id
        LEFT JOIN Coupons c ON p.coupon_id = c.id
        ORDER BY o.id DESC
        LIMIT 5
        """
        cursor.execute(query)
        rows = cursor.fetchall()

        if not rows:
            print("没有找到订单数据。")
        else:
            for row in rows:
                print(f"Order ID: {row['order_id']} | Order No: {row['order_no']} | "
                      f"Payment ID: {row['payment_id']} | Payment.coupon_id: {row['payment_coupon_id']} | "
                      f"Coupon ID: {row['coupon_id']} | Code: {row['coupon_code']}")
    except Exception as e:
        print(f"Query error: {e}")

    print("\n--- 2. 检查 Payments 表中 coupon_id 的分布 ---")
    try:
        cursor.execute("SELECT coupon_id, COUNT(*) as cnt FROM Payments GROUP BY coupon_id")
        p_counts = cursor.fetchall()
        for row in p_counts:
            print(f"coupon_id: {row['coupon_id']} | Count: {row['cnt']}")
    except Exception as e:
        print(f"Query error: {e}")

    print("\n--- 3. 检查 Coupons 表中的数据 ---")
    try:
        cursor.execute("SELECT id, coupon_code FROM Coupons LIMIT 10")
        c_rows = cursor.fetchall()
        if not c_rows:
            print("Coupons 表为空。")
        else:
            for row in c_rows:
                print(f"ID: {row['id']} | Code: {row['coupon_code']}")
    except Exception as e:
        print(f"Query error: {e}")

    print("\n--- 4. 检查 User_Coupons 表（验证是否存的是领取记录 ID） ---")
    try:
        cursor.execute("SELECT id, coupon_id, user_id FROM User_Coupons LIMIT 10")
        uc_rows = cursor.fetchall()
        if not uc_rows:
            print("User_Coupons 表为空。")
        else:
            for row in uc_rows:
                print(f"UC_ID: {row['id']} | Coupon_ID: {row['coupon_id']} | User_ID: {row['user_id']}")
    except Exception as e:
        print(f"Query error: {e}")

    conn.close()

if __name__ == "__main__":
    debug_coupons()
