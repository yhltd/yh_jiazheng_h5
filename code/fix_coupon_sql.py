import re
import os

FILE_PATH = r'D:\yh_soft\yh_jiazheng_h5\code\app.py'

def fix_sql():
    with open(FILE_PATH, 'r', encoding='utf-8') as f:
        content = f.read()

    # 匹配模式：匹配从 LEFT JOIN Payments 开始到 LEFT JOIN Coupons 结束的片段
    # 考虑到可能的空格和换行
    pattern = r'(LEFT JOIN Payments p ON o\.id = p\.order_id\s+LEFT JOIN Coupons c ON p\.coupon_id = c\.id)'

    # 替换为桥接 User_Coupons 的版本
    replacement = (
        'LEFT JOIN Payments p ON o.id = p.order_id\n'
        '        LEFT JOIN User_Coupons uc ON p.coupon_id = uc.id\n'
        '        LEFT JOIN Coupons c ON uc.coupon_id = c.id'
    )

    # 我们需要处理两种缩进情况（导出 Excel 和 列表页）
    # 方案：使用一个更灵活的正则，捕捉两端

    # 1. 处理导出 Excel 部分 (缩进约为 8 空格)
    content = re.sub(
        r'LEFT JOIN Payments p ON o\.id = p\.order_id\s+LEFT JOIN Coupons c ON p\.coupon_id = c\.id',
        'LEFT JOIN Payments p ON o.id = p.order_id\n        LEFT JOIN User_Coupons uc ON p.coupon_id = uc.id\n        LEFT JOIN Coupons c ON uc.coupon_id = c.id',
        content
    )

    # 2. 处理列表页部分 (缩进约为 8 空格)
    # 由于上面的 sub 是全局替换，如果两处模式一致，一次就都换了。
    # 检查是否还存在未替换的

    with open(FILE_PATH, 'w', encoding='utf-8') as f:
        f.write(content)
    print("Successfully updated coupon JOIN logic in app.py")

if __name__ == '__main__':
    fix_sql()
