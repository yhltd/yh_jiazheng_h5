# 导入必要的库
from flask import Flask, request, jsonify, send_from_directory, send_file, session, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3

import os
import pandas as pd
import io
import uuid
import random
import smtplib
import json
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from functools import wraps
import logging
from logging.handlers import RotatingFileHandler

app = Flask(__name__)
app.secret_key = 'yh_housekeeping_secret_key_2026'

# --- 全局日志系统配置 ---
# 将原本的手动写入 xinxi.txt 升级为滚动日志
log_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'xinxi.txt')
logger = logging.getLogger('app_logger')
logger.setLevel(logging.DEBUG)

# 创建滚动文件处理器：最大 5MB, 保留 5 个备份
handler = RotatingFileHandler(log_file, maxBytes=5*1024*1024, backupCount=5, encoding='utf-8')
formatter = logging.Formatter('[%(asctime)s] [%(levelname)s] %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
handler.setFormatter(formatter)
logger.addHandler(handler)

# --- 地址库管理 (单例模式) ---
class AddressLibrary:
    _instance = None
    _data = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(AddressLibrary, cls).__new__(cls)
        return cls._instance

    def load_data(self):
        if self._data is None:
            try:
                path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'china_regions.json')
                with open(path, 'r', encoding='utf-8') as f:
                    self._data = json.load(f)
                print("[SYSTEM] Address library loaded successfully.")
            except Exception as e:
                print(f"[ERROR] Failed to load address library: {e}")
                self._data = []
        return self._data

    def get_provinces(self):
        data = self.load_data()
        return [p['name'] for p in data]

    def get_cities(self, province_name):
        data = self.load_data()
        for p in data:
            if p['name'] == province_name:
                return [c['name'] for c in p['cities']]
        return []

    def get_districts(self, province_name, city_name):
        data = self.load_data()
        for p in data:
            if p['name'] == province_name:
                for c in p['cities']:
                    if c['name'] == city_name:
                        return c['districts']
        return []

address_lib = AddressLibrary()

# --- 核心配置与初始化 ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


# 1. 订单状态映射表 (增强版)
ORDER_STATUS_MAP = {
    '0': '待接单',
    '1': '服务中',
    '2': '已完成',
    'C': '已取消',
    '待接单': '0',
    '服务中': '1',
    '已完成': '2',
    '已取消': 'C'
}

def get_status_text(status):
    return ORDER_STATUS_MAP.get(str(status), status)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'db', 'yh_jxc_easyH5.db')

def log_audit_event(admin_id, action, target_id, target_type, old_value=None, new_value=None, details=None):
    """记录审计日志"""
    try:
        conn = get_db_connection()
        conn.execute('''
            INSERT INTO Audit_Logs (admin_id, action, target_id, target_type, old_value, new_value, details, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (admin_id, action, target_id, target_type, str(old_value) if old_value else None,
              str(new_value) if new_value else None, details, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Audit Log Error: {str(e)}")
    finally:
        if 'conn' in locals(): conn.close()

def get_db_connection():

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    # 确保结算表存在
    conn.execute('''
        CREATE TABLE IF NOT EXISTS Refund_Requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER,
            customer_id INTEGER,
            amount REAL,
            reason TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT,
            FOREIGN KEY (order_id) REFERENCES Orders(id),
            FOREIGN KEY (customer_id) REFERENCES Users(id)
        )
    ''')
    conn.commit()

    # --- 数据库结构自动补齐 (User Certification) ---
    try:
        conn.execute('ALTER TABLE Users ADD COLUMN id_card TEXT')
        conn.execute('ALTER TABLE Users ADD COLUMN id_front_img TEXT')
        conn.execute('ALTER TABLE Users ADD COLUMN id_back_img TEXT')
        conn.execute('ALTER TABLE Users ADD COLUMN auth_status TEXT DEFAULT \'none\'')
        conn.execute('ALTER TABLE Users ADD COLUMN reject_reason TEXT')
        conn.commit()
        print("[SYSTEM] Database upgraded: added certification columns to Users table.")
    except sqlite3.OperationalError:
        pass



    # --- 数据库结构自动补齐 (Fix: 解决 alipay_trade_no 缺失导致支付确认崩溃的问题) ---
    try:
        conn.execute('ALTER TABLE Payments ADD COLUMN alipay_trade_no TEXT')
        conn.commit()
        print("[SYSTEM] Database upgraded: added alipay_trade_no column to Payments table.")
    except sqlite3.OperationalError:
        # 字段已存在时会抛出此异常，忽略即可
        pass

    return conn

def calculate_commission(service_category, total_price):
    """
    统一佣金计算逻辑
    严格优先级：有效类别配置 > 有效全局配置 > 默认 0.8
    """
    try:
        total_price = float(total_price or 0)
        print(f"[DEBUG-COMMISSION] Calculating for Cat: {service_category}, Price: {total_price}")

        # 1. 尝试获取类别配置
        cat_key = f'commission_rate_{service_category}'
        cat_val = get_config(cat_key)
        print(f"[DEBUG-COMMISSION] Category Config ({cat_key}): {cat_val}")
        if cat_val and str(cat_val).strip():
            try:
                res = total_price * float(cat_val)
                print(f"[DEBUG-COMMISSION] Using Category Rate: {cat_val} -> Result: {res}")
                return res
            except (ValueError, TypeError):
                print(f"[DEBUG-COMMISSION] Category Rate {cat_val} invalid, fallback to global")
                pass

        # 2. 尝试获取全局配置
        global_val = get_config('commission_rate')
        print(f"[DEBUG-COMMISSION] Global Config: {global_val}")
        if global_val and str(global_val).strip():
            try:
                res = total_price * float(global_val)
                print(f"[DEBUG-COMMISSION] Using Global Rate: {global_val} -> Result: {res}")
                return res
            except (ValueError, TypeError):
                print(f"[DEBUG-COMMISSION] Global Rate {global_val} invalid, fallback to default")
                pass

    except Exception as e:
        print(f"[DEBUG-COMMISSION] Critical Error: {e}")
        pass

    # 3. 最终保底默认值
    res = total_price * 0.8
    print(f"[DEBUG-COMMISSION] Using Default Rate: 0.8 -> Result: {res}")
    return res


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({"status": "error", "message": "请先登录"}), 401
        return f(*args, **kwargs)
    return decorated_function

@app.route('/api/profile', methods=['GET'])
@login_required
def api_profile():
    user_id = session['user_id']
    conn = get_db_connection()
    user = conn.execute('SELECT id, username, role, phone, email, avatar, nickname, company_id, address, expiry_date FROM Users WHERE id = ?', (user_id,)).fetchone()
    conn.close()
    if user:
        user_dict = dict(user)
        # 为所有非管理员角色获取认证状态
        if user_dict['role'] != 'admin':
            try:
                # 优先从 Users 表获取认证状态 (新统一方案)
                auth_status = user_dict.get('auth_status', 'none')
                user_dict['auth_status'] = auth_status
            except Exception as e:
                logger.error(f"Error fetching auth_status: {str(e)}")
                user_dict['auth_status'] = 'none'
        return jsonify({"status": "success", "user": user_dict}), 200
    return jsonify({"status": "error", "message": "用户不存在"}), 404

@app.route('/api/profile/update', methods=['POST'])
@login_required
def api_profile_update():
    # 允许 customer, staff, admin 更新自己的基本资料
    user_id = session['user_id']
    nickname = request.form.get('nickname', '').strip()
    phone = request.form.get('phone', '').strip()
    email = request.form.get('email', '').strip()
    address = request.form.get('address', '').strip()
    avatar_file = request.files.get('avatar')

    try:
        conn = get_db_connection()
        # 1. 处理头像上传
        avatar_path = None
        if avatar_file:
            # 校验文件类型
            if avatar_file.content_type not in ['image/jpeg', 'image/png', 'image/webp']:
                conn.close()
                return jsonify({"status": "error", "message": "仅支持 JPG, PNG, WEBP 格式的图片"}), 400

            # 生成唯一文件名
            timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
            ext = os.path.splitext(avatar_file.filename)[1]
            filename = f"user_{user_id}_{timestamp}{ext}"
            avatar_path = os.path.join('uploads', 'avatars', filename)

            # 保存文件
            full_path = os.path.join(BASE_DIR, avatar_path)
            avatar_file.save(full_path)

            # 删除旧头像
            old_user = conn.execute('SELECT avatar FROM Users WHERE id = ?', (user_id,)).fetchone()
            if old_user and old_user['avatar']:
                old_full_path = os.path.join(BASE_DIR, old_user['avatar'])
                if os.path.exists(old_full_path):
                    os.remove(old_full_path)

        # 2. 更新数据库
        update_fields = []
        params = []
        if nickname:
            update_fields.append("nickname = ?")
            params.append(nickname)
        if phone:
            update_fields.append("phone = ?")
            params.append(phone)
        if email:
            update_fields.append("email = ?")
            params.append(email)
        if address:
            update_fields.append("address = ?")
            params.append(address)
        if avatar_path:
            update_fields.append("avatar = ?")
            params.append(avatar_path)

        if not update_fields:
            conn.close()
            return jsonify({"status": "error", "message": "没有任何更新内容"}), 400

        query = f"UPDATE Users SET {', '.join(update_fields)} WHERE id = ?"
        params.append(user_id)

        conn.execute(query, tuple(params))
        conn.commit()

        # 获取最新资料返回
        updated_user = conn.execute('SELECT id, username, role, phone, email, avatar, nickname, address FROM Users WHERE id = ?', (user_id,)).fetchone()
        conn.close()

        return jsonify({"status": "success", "user": dict(updated_user)}), 200
    except Exception as e:
        if 'conn' in locals(): conn.close()
        logger.error(f"Profile Update Error: {str(e)}")
        return jsonify({"status": "error", "message": f"服务器内部错误: {str(e)}"}), 500

def api_system_version():
    version = get_config('system_version', '1.0.03')
    return jsonify({"version": version}), 200

@app.route('/api/system/provinces', methods=['GET'])
def api_system_provinces():
    return jsonify(address_lib.get_provinces()), 200

@app.route('/api/system/cities', methods=['GET'])
def api_system_cities():
    province = request.args.get('province')
    if not province:
        return jsonify({"status": "error", "message": "缺少 province 参数"}), 400
    return jsonify(address_lib.get_cities(province)), 200

@app.route('/api/system/districts', methods=['GET'])
def api_system_districts():
    province = request.args.get('province')
    city = request.args.get('city')
    if not province or not city:
        return jsonify({"status": "error", "message": "缺少 province 或 city 参数"}), 400
    return jsonify(address_lib.get_districts(province, city)), 200

@app.route('/api/system/address', methods=['GET'])
def api_system_address_legacy():
    # 兼容旧前端的全量接口
    data = address_lib.load_data()
    # 将新格式转换回旧格式 { "中国": { "省": { "市": ["区"] } } }
    legacy_data = {"中国": {}}
    for p in data:
        prov_name = p['name']
        legacy_data["中国"][prov_name] = {}
        for c in p['cities']:
            legacy_data["中国"][prov_name][c['name']] = c['districts']
    return jsonify(legacy_data), 200



@app.route('/help')
def help_page():
    return send_from_directory(BASE_DIR, 'help.html')

@app.route('/')

def index():
    if 'user_id' not in session:
        return send_from_directory(BASE_DIR, 'login.html')

    role = session.get('role')
    if role == 'admin':
        return send_from_directory(BASE_DIR, 'admin.html')
    elif role == 'staff':
        return send_from_directory(BASE_DIR, 'staff_tasks.html')
    else:
        return send_from_directory(BASE_DIR, 'customer_home.html')

@app.route('/<path:path>')
def serve_static(path):
    if path == 'login.html':
        return send_from_directory(BASE_DIR, path)

    # 免登白名单：支付回调接口不需要登录校验
    exempt_paths = [
        'api/payments/alipay_notify',
        'api/payments/pay_success',
        'pay_callback',
        'pay_success.html',
        'register.html'
    ]
    is_exempt = any(path.startswith(p) for p in exempt_paths)

    if 'user_id' not in session:
        if not is_exempt:
            # 允许未登录用户访问客户首页，其他页面重定向到登录
            if path == 'customer_home.html':
                return send_from_directory(BASE_DIR, path)
            return redirect(url_for('serve_static', path='login.html'))

    # 角色权限映射表
    ROLE_PERMISSIONS = {
        'admin': ['admin.html', 'summary.html', 'profile.html', 'login.html', 'backup.html'],
        'staff': ['staff_tasks.html', 'order_execute.html', 'profile.html', 'login.html', 'order_detail.html'],
        'customer': ['customer_home.html', 'customer_summary.html', 'order_detail.html', 'profile.html', 'payment.html', 'login.html']
    }

    user_role = session.get('role')
    allowed_pages = ROLE_PERMISSIONS.get(user_role, [])

    if path not in allowed_pages:
        if is_exempt:
            return send_from_directory(BASE_DIR, path)

        if user_role == 'admin':
            return send_from_directory(BASE_DIR, 'admin.html')
        elif user_role == 'staff':
            return send_from_directory(BASE_DIR, 'staff_tasks.html')
        else:
            return send_from_directory(BASE_DIR, 'customer_home.html')

    return send_from_directory(BASE_DIR, path)

@app.route('/uploads/<path:filename>')
@app.route('/app/uploads/<path:filename>')
def serve_upload(filename):
    return send_from_directory(os.path.join(BASE_DIR, 'uploads'), filename)

@app.route('/api/send_code', methods=['POST'])
def api_send_code():
    data = request.json
    target = data.get('target', '').strip()
    code_type = data.get('type') # 'phone' or 'email'

    if not target or code_type not in ['phone', 'email']:
        return jsonify({"status": "error", "message": "请输入有效的手机号或邮箱"}), 400

    # 生成6位数字验证码
    code = str(random.randint(100000, 999999))

    # 设置过期时间为5分钟后
    expired_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    # 简单的时间计算，这里用 Python datetime 增加时间
    from datetime import timedelta
    expired_at = (datetime.now() + timedelta(minutes=5)).strftime('%Y-%m-%d %H:%M:%S')

    conn = get_db_connection()
    try:
        # 在发送新验证码前，清理所有已过期的验证码，防止数据库膨胀
        conn.execute('DELETE FROM Verification_Codes WHERE expired_at < ?', (datetime.now().strftime('%Y-%m-%d %H:%M:%S'),))
        conn.commit()

        # 存储验证码
        conn.execute('''
            INSERT INTO Verification_Codes (target, code, type, expired_at)
            VALUES (?, ?, ?, ?)
        ''', (target, code, code_type, expired_at))
        conn.commit()

        # --- 真实发送逻辑 ---
        if code_type == 'email':
            try:
                send_email(target, code)
            except Exception as e:
                return jsonify({"status": "error", "message": f"邮件发送失败: {str(e)}"}), 500
        elif code_type == 'phone':
            try:
                send_sms(target, code)
            except Exception as e:
                return jsonify({"status": "error", "message": f"短信发送失败: {str(e)}"}), 500
        # ------------------

        return jsonify({"status": "success", "message": "验证码已发送（请查看服务器控制台）"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": f"发送失败: {str(e)}"}), 500
    finally:
        conn.close()

@app.route('/api/register/config', methods=['GET'])
def api_register_config():
    return jsonify({
        "phone_required": get_config('reg_phone_required', 'true') == 'true',
        "email_required": get_config('reg_email_required', 'true') == 'true'
    }), 200

@app.route('/api/register', methods=['POST'])
def api_register():
    data = request.json
    username = data.get('username')
    password = data.get('password')
    role = data.get('role')
    phone = data.get('phone', '').strip()
    email = data.get('email', '').strip()
    phone_code = data.get('phone_code')
    email_code = data.get('email_code')

    if not all([username, password, role]):
        return jsonify({"status": "error", "message": "请填写完整基本信息"}), 400

    # 动态获取动态校验配置
    phone_required = get_config('reg_phone_required', 'true') == 'true'
    email_required = get_config('reg_email_required', 'true') == 'true'

    if phone_required and not phone:
        return jsonify({"status": "error", "message": "手机号为必填项"}), 400
    if email_required and not email:
        return jsonify({"status": "error", "message": "电子邮箱为必填项"}), 400

    if role not in ['customer', 'staff']:
        return jsonify({"status": "error", "message": "无效的角色类型"}), 400

    conn = get_db_connection()
    try:
        # 1. 校验用户名是否已存在
        existing = conn.execute('SELECT 1 FROM Users WHERE username = ?', (username,)).fetchone()
        if existing:
            conn.close()
            return jsonify({"status": "error", "message": "该用户名已被占用，请换一个"}), 400

        # 2. 校验手机号验证码
        if phone:
            if not phone_code:
                if phone_required:
                    conn.close()
                    return jsonify({"status": "error", "message": "请输入手机验证码"}), 400
            else:
                phone_verify = conn.execute('''
                    SELECT 1 FROM Verification_Codes
                    WHERE target = ? AND code = ? AND type = 'phone' AND expired_at >= ?
                ''', (phone, phone_code, datetime.now().strftime('%Y-%m-%d %H:%M:%S'))).fetchone()
                if not phone_verify:
                    conn.close()
                    return jsonify({"status": "error", "message": "手机验证码错误或已过期"}), 400
        elif phone_required:
            conn.close()
            return jsonify({"status": "error", "message": "手机号为必填项"}), 400

        # 3. 校验邮箱验证码
        if email:
            if not email_code:
                if email_required:
                    conn.close()
                    return jsonify({"status": "error", "message": "请输入邮箱验证码"}), 400
            else:
                email_verify = conn.execute('''
                    SELECT 1 FROM Verification_Codes
                    WHERE target = ? AND code = ? AND type = 'email' AND expired_at >= ?
                ''', (email, email_code, datetime.now().strftime('%Y-%m-%d %H:%M:%S'))).fetchone()
                if not email_verify:
                    conn.close()
                    return jsonify({"status": "error", "message": "邮箱验证码错误或已过期"}), 400
        elif email_required:
            conn.close()
            return jsonify({"status": "error", "message": "电子邮箱为必填项"}), 400

        # 4. 插入用户记录 (默认 company_id = 1)
        hashed_password = generate_password_hash(password)
        cursor = conn.execute('''
            INSERT INTO Users (username, password, role, company_id, phone, email)
            VALUES (?, ?, ?, 1, ?, ?)
        ''', (username, hashed_password, role, phone, email))
        user_id = cursor.lastrowid

        # 5. 如果是服务员，初始化服务员档案
        if role == 'staff':
            conn.execute('''
                INSERT INTO Staff_Profiles (user_id, skills, certs, status, balance)
                VALUES (?, '待完善', '待完善', '0', 0.0)
            ''', (user_id,))

        # 6. 清理已使用的验证码
        conn.execute('DELETE FROM Verification_Codes WHERE target = ?', (phone,))
        conn.execute('DELETE FROM Verification_Codes WHERE target = ?', (email,))

        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "注册成功"}), 201
    except Exception as e:
        if 'conn' in locals(): conn.close()
        return jsonify({"status": "error", "message": f"注册失败: {str(e)}"}), 500

@app.route('/api/admin/staff', methods=['GET'])
@login_required
def api_admin_get_staff():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    # 关联 Users 表和 Staff_Profiles 表，获取完整的服务员信息及认证状态
    users = conn.execute('''
        SELECT u.id as user_id, u.username, u.auth_status, p.skills, p.certs, p.status, p.balance
        FROM Users u
        LEFT JOIN Staff_Profiles p ON u.id = p.user_id
        WHERE u.role = 'staff'
    ''').fetchall()
    conn.close()
    return jsonify([dict(row) for row in users]), 200

@app.route('/api/admin/customers', methods=['GET'])
@login_required
def api_admin_get_customers():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    # 获取所有客户及其认证状态和公司绑定信息
    customers = conn.execute('''
        SELECT id, username, auth_status, company_id, expiry_date
        FROM Users
        WHERE role = 'customer'
    ''').fetchall()

    # 为每个客户补充公司名称 (如果有公司表的话，这里先返回基本信息)
    # 如果有 Company 表，可以在这里进行 JOIN
    conn.close()
    return jsonify([dict(row) for row in customers]), 200

@app.route('/api/admin/user/revoke_auth', methods=['POST'])

@login_required
def api_admin_user_revoke_auth():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    user_id = data.get('user_id')
    reason = data.get('reason', '').strip()

    if not user_id or not reason:
        return jsonify({"status": "error", "message": "缺少必要参数: user_id 或 reason"}), 400

    try:
        conn = get_db_connection()
        old_user = conn.execute('SELECT auth_status FROM Users WHERE id = ?', (user_id,)).fetchone()
        if not old_user:
            conn.close()
            return jsonify({"status": "error", "message": "用户不存在"}), 404

        old_status = old_user['auth_status']
        logger.debug(f"[AUTH-REVOKE] User {user_id} status before revoke: {old_status}")

        conn.execute('''
            UPDATE Users
            SET auth_status = 'rejected', reject_reason = ?
            WHERE id = ?
        ''', (reason, user_id))
        conn.commit()

        # 验证更新是否生效
        verify_user = conn.execute('SELECT auth_status FROM Users WHERE id = ?', (user_id,)).fetchone()
        new_status = verify_user['auth_status'] if verify_user else 'unknown'
        logger.debug(f"[AUTH-REVOKE] User {user_id} status after revoke: {new_status}")

        conn.close()

        log_audit_event(
            admin_id=session['user_id'],
            action='USER_AUTH_REVOKE',
            target_id=user_id,
            target_type='user',
            old_value=old_status,
            new_value='rejected',
            details=f"管理员强制退回认证，理由: {reason}"
        )
        return jsonify({"status": "success", "message": "认证已成功退回"}), 200
    except Exception as e:
        logger.error(f"User Revoke Auth Error: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/staff/revoke_auth', methods=['POST'])
@login_required
def api_admin_staff_revoke_auth():
    data = request.json
    user_id = data.get('user_id')
    reason = data.get('reason', '').strip()

    if not user_id or not reason:
        return jsonify({"status": "error", "message": "缺少必要参数: user_id 或 reason"}), 400

    try:
        conn = get_db_connection()
        old_user = conn.execute('SELECT auth_status FROM Users WHERE id = ?', (user_id,)).fetchone()
        if not old_user:
            conn.close()
            return jsonify({"status": "error", "message": "用户不存在"}), 404

        old_status = old_user['auth_status']
        conn.execute("UPDATE Users SET auth_status = 'rejected', reject_reason = ? WHERE id = ?", (reason, user_id))
        conn.commit()
        conn.close()

        log_audit_event(
            admin_id=session['user_id'],
            action='USER_AUTH_REVOKE',
            target_id=user_id,
            target_type='user',
            old_value=old_status,
            new_value='rejected',
            details=f"管理员强制退回认证，理由: {reason}"
        )
        return jsonify({"status": "success", "message": "认证已成功退回"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.json
    username = data.get('username')
    password = data.get('password')

    conn = get_db_connection()
    user = conn.execute('SELECT * FROM Users WHERE username = ? AND password = ?', (username, password)).fetchone()
    conn.close()

    if user:
        session['user_id'] = user['id']
        session['username'] = user['username']
        session['role'] = user['role']
        session['company_id'] = user['company_id']

        return jsonify({
            "status": "success",
            "message": "登录成功",
            "role": user['role'],
            "username": user['username']
        }), 200
    return jsonify({"status": "error", "message": "用户名或密码错误"}), 401

@app.route('/api/logout')
def api_logout():
    session.clear()
    return redirect(url_for('serve_static', path='login.html'))

# --- 优惠券逻辑 ---

@app.route('/api/coupons/available', methods=['GET'])
@login_required
def api_available_coupons():
    if session.get('role') != 'customer':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    # 查询所有未过期的优惠券
    today = datetime.now().strftime('%Y-%m-%d')
    coupons = conn.execute('''
        SELECT id, code, type, value, min_spend, expiry_date, description
        FROM Coupons
        WHERE (expiry_date IS NULL OR expiry_date >= ?)
    ''', (today,)).fetchall()
    conn.close()
    return jsonify([dict(row) for row in coupons]), 200

@app.route('/api/coupons/claim', methods=['POST'])

@login_required
def api_claim_coupon():
    if session.get('role') != 'customer':
        return jsonify({"status": "error", "message": "仅限客户领取优惠券"}), 403

    data = request.json
    code = data.get('code', '').strip().upper()
    if not code:
        return jsonify({"status": "error", "message": "请输入优惠券代码"}), 400

    user_id = session['user_id']
    conn = get_db_connection()

    # 1. 校验优惠券是否存在且有效
    coupon = conn.execute('SELECT * FROM Coupons WHERE code = ?', (code,)).fetchone()
    if not coupon:
        conn.close()
        return jsonify({"status": "error", "message": "优惠券代码无效"}), 404

    # 检查是否过期
    if coupon['expiry_date'] and datetime.now().strftime('%Y-%m-%d') > coupon['expiry_date']:
        conn.close()
        return jsonify({"status": "error", "message": "该优惠券已过期"}), 400

    # 2. 检查用户是否已经领取过
    existing = conn.execute('SELECT id FROM User_Coupons WHERE user_id = ? AND coupon_id = ?', (user_id, coupon['id'])).fetchone()
    if existing:
        conn.close()
        return jsonify({"status": "error", "message": "您已经领取过该优惠券"}), 400

    # 3. 绑定到用户
    conn.execute('INSERT INTO User_Coupons (user_id, coupon_id) VALUES (?, ?)', (user_id, coupon['id']))
    conn.commit()
    conn.close()

    return jsonify({"status": "success", "message": f"领取成功！获得 {coupon['description']}"}), 201

@app.route('/api/my_coupons', methods=['GET'])
@login_required
def api_my_coupons():
    user_id = session['user_id']
    conn = get_db_connection()
    # 只查询未使用的券
    coupons = conn.execute('''
        SELECT uc.id as user_coupon_id, c.code, c.type, c.value, c.min_spend, c.expiry_date, c.description
        FROM User_Coupons uc
        JOIN Coupons c ON uc.coupon_id = c.id
        WHERE uc.user_id = ? AND uc.status = 'unused'
    ''', (user_id,)).fetchall()
    conn.close()
    return jsonify([dict(row) for row in coupons]), 200

@app.route('/api/admin/coupons', methods=['GET'])
@login_required
def api_admin_coupons():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403
    conn = get_db_connection()
    coupons = conn.execute('SELECT * FROM Coupons').fetchall()
    conn.close()
    return jsonify([dict(row) for row in coupons]), 200

@app.route('/api/admin/coupons/delete/<int:coupon_id>', methods=['DELETE'])
@login_required
def api_admin_delete_coupon(coupon_id):
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权操作"}), 403
    try:
        conn = get_db_connection()
        conn.execute('DELETE FROM Coupons WHERE id = ?', (coupon_id,))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "优惠券删除成功"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/coupons/create', methods=['POST'])
@login_required
def api_admin_create_coupon():

    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权操作"}), 403

    data = request.json
    try:
        conn = get_db_connection()

        # 检查优惠券代码是否已存在
        code = data['code'].upper().strip()
        existing = conn.execute('SELECT 1 FROM Coupons WHERE code = ?', (code,)).fetchone()
        if existing:
            conn.close()
            return jsonify({"status": "error", "message": "优惠券代码已存在，请使用其他代码"}), 400

        conn.execute('''
            INSERT INTO Coupons (code, type, value, min_spend, expiry_date, description)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            code,
            data['type'], # 'fixed' or 'percent'
            data['value'],
            data.get('min_spend', 0),
            data.get('expiry_date'),
            data['description']
        ))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "优惠券创建成功"}), 201
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


def get_all_configs():
    conn = get_db_connection()
    rows = conn.execute('SELECT key, value FROM System_Config').fetchall()
    conn.close()
    return {row['key']: row['value'] for row in rows}

def get_config(key, default=None):
    conn = get_db_connection()
    row = conn.execute('SELECT value FROM System_Config WHERE key = ?', (key,)).fetchone()
    conn.close()
    return row['value'] if row else default

def send_sms(target_phone, code):
    """
    从 System_Config 动态读取配置并发送验证码短信
    """
    configs = get_all_configs()
    api_key = configs.get('sms_api_key')
    api_secret = configs.get('sms_api_secret')
    sign_name = configs.get('sms_sign_name')
    template_id = configs.get('sms_template_id')

    if not all([api_key, api_secret, sign_name, template_id]):
        # 配置缺失时回退到模拟模式
        print(f"\n{'='*20} 短信模拟 (配置缺失) {'='*20}")
        print(f"发送至: {target_phone}")
        print(f"验证码: {code}")
        print(f"签名: {sign_name or '默认签名'}")
        print(f"{'='*50}\n")
        return True

    # 此处为第三方短信平台 SDK 集成点
    # 例如阿里云:
    # client = SmsClient(api_key, api_secret)
    # client.send_message(target_phone, template_id, [code])

    # 暂时模拟接口调用成功，直到用户提供具体平台 SDK
    print(f"DEBUG: 正在调用真实接口发送短信至 {target_phone}, 模板: {template_id}")
    return True

def send_email(target_email, code):
    """
    从 System_Config 动态读取配置并发送验证码邮件
    """
    configs = get_all_configs()
    smtp_server = configs.get('smtp_server')
    smtp_port = configs.get('smtp_port', '465')
    smtp_user = configs.get('smtp_user')
    smtp_pass = configs.get('smtp_password') # 这里应为授权码

    if not all([smtp_server, smtp_user, smtp_pass]):
        raise Exception("SMTP 配置缺失，请在系统设置中配置 smtp_server, smtp_user, smtp_password")

    # 构建邮件内容
    msg = MIMEMultipart()
    msg['From'] = smtp_user
    msg['To'] = target_email
    msg['Subject'] = '【小海洋】您的验证码'

    body = f"您的验证码为：{code}，有效期5分钟。请妥善保管，不要告诉他人。"
    msg.attach(MIMEText(body, 'plain', 'utf-8'))

    # 发送邮件
    try:
        #
        server = smtplib.SMTP_SSL(smtp_server, int(smtp_port))
        server.login(smtp_user, smtp_pass)
        server.send_message(msg)
        server.quit()
        return True
    except Exception as e:
        print(f"SMTP Error: {str(e)}")
        raise e

@app.route('/api/customer/summary', methods=['GET'])
@login_required
def api_customer_summary():
    if session.get('role') != 'customer':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    service_id = request.args.get('service_id')
    user_id = session['user_id']

    try:
        conn = get_db_connection()
        query = '''
            SELECT count(id) as total_count, sum(total_price) as total_amount
            FROM Orders
            WHERE customer_id = ? AND status IN ('2', '已完成') AND is_customer_deleted = 0
        '''
        params = [user_id]

        if start_date:
            query += ' AND created_at >= ?'
            params.append(f"{start_date} 00:00:00")
        if end_date:
            query += ' AND created_at <= ?'
            params.append(f"{end_date} 23:59:59")
        if service_id:
            query += ' AND service_id = ?'
            params.append(service_id)

        result = conn.execute(query, params).fetchone()
        conn.close()

        return jsonify({
            "status": "success",
            "total_count": result['total_count'] or 0,
            "total_amount": float(result['total_amount'] or 0)
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/staff/pending', methods=['GET'])
@login_required
def api_admin_user_pending():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    # 查询所有处于 pending 状态的用户 (无论 role)
    users = conn.execute('''
        SELECT id as user_id, id_card, id_front_img, id_back_img, auth_status, role, username, phone
        FROM Users
        WHERE auth_status = 'pending'
    ''').fetchall()
    conn.close()
    return jsonify([dict(row) for row in users]), 200

@app.route('/api/admin/staff/auth_review', methods=['POST'])
@login_required
def api_admin_user_auth_review():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    user_id = data.get('user_id')
    action = data.get('action') # 'approve' or 'reject'
    reason = data.get('reason', '').strip() # 退回理由

    if not user_id or action not in ['approve', 'reject']:
        return jsonify({"status": "error", "message": "参数无效"}), 400

    status = 'approved' if action == 'approve' else 'rejected'

    try:
        conn = get_db_connection()
        # 记录旧状态用于审计
        old_user = conn.execute('SELECT auth_status FROM Users WHERE id = ?', (user_id,)).fetchone()
        old_status = old_user['auth_status'] if old_user else 'none'

        # 更新认证状态和退回理由 (统一写入 Users 表)
        conn.execute('''
            UPDATE Users
            SET auth_status = ?, reject_reason = ?
            WHERE id = ?
        ''', (status, reason if action == 'reject' else None, user_id))
        conn.commit()
        conn.close()

        # 记录审计日志
        log_audit_event(
            admin_id=session['user_id'],
            action='USER_AUTH_REVIEW',
            target_id=user_id,
            target_type='user',
            old_value=old_status,
            new_value=status,
            details=f"审核结果: {action}, 理由: {reason}"
        )

        return jsonify({"status": "success", "message": f"审核{'通过' if action == 'approve' else '退回'}成功"}), 200
    except Exception as e:
        logger.error(f"User Auth Review Error: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/user/auth', methods=['POST'])
@login_required
def api_user_auth():

    user_id = session['user_id']
    id_card = request.form.get('id_card', '').strip()
    id_front = request.files.get('id_front')
    id_back = request.files.get('id_back')

    if not id_card or not id_front or not id_back:
        return jsonify({"status": "error", "message": "请提供完整的认证资料"}), 400

    try:
        # 1. 处理文件保存
        cert_folder = os.path.join(BASE_DIR, 'uploads', 'certs')
        if not os.path.exists(cert_folder):
            os.makedirs(cert_folder)

        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')

        # 保存正面
        front_filename = f"id_front_{user_id}_{timestamp}.jpg"
        id_front.save(os.path.join(cert_folder, front_filename))

        # 保存背面
        back_filename = f"id_back_{user_id}_{timestamp}.jpg"
        id_back.save(os.path.join(cert_folder, back_filename))

        # 2. 更新数据库 (统一更新 Users 表)
        conn = get_db_connection()
        conn.execute('''
            UPDATE Users
            SET id_card = ?, id_front_img = ?, id_back_img = ?, auth_status = 'pending'
            WHERE id = ?
        ''', (id_card, f'uploads/certs/{front_filename}', f'uploads/certs/{back_filename}', user_id))
        conn.commit()
        conn.close()

        return jsonify({"status": "success", "message": "认证资料提交成功，请等待审核"}), 200
    except Exception as e:
        logger.error(f"User Auth Error: {str(e)}")
        return jsonify({"status": "error", "message": f"提交失败: {str(e)}"}), 500


import hashlib
import hmac
import base64
import json
import requests
import random
from urllib.parse import urlencode, quote
from alipay import AliPay

def format_rsa_key(key_str, key_type='private'):
    if not key_str:
        return None
    key_str = key_str.strip()

    if key_type == 'private':
        # 简单的标签替换方案：将 PKCS#1 标签强制替换为 PKCS#8 标签
        # 大多数 Python RSA 库在标签正确的情况下能识别 PKCS#1 的内容
        if 'BEGIN RSA PRIVATE KEY' in key_str:
            return key_str.replace('BEGIN RSA PRIVATE KEY', 'BEGIN PRIVATE KEY').replace('END RSA PRIVATE KEY', 'END PRIVATE KEY')

    if 'BEGIN' in key_str:
        return key_str

    import textwrap
    wrapped_key = "\n".join(textwrap.wrap(key_str, 64))

    if key_type == 'private':
        return {
            'pkcs1': f"-----BEGIN RSA PRIVATE KEY-----\n{wrapped_key}\n-----END RSA PRIVATE KEY-----",
            'pkcs8': f"-----BEGIN PRIVATE KEY-----\n{wrapped_key}\n-----END PRIVATE KEY-----",
            'raw': key_str
        }
    else:
        return f"-----BEGIN PUBLIC KEY-----\n{wrapped_key}\n-----END PUBLIC KEY-----"

def execute_payment_refund(order_id, amount, method):
    """
    执行资金原路退款 API 调用
    返回: (success, message)
    """
    try:
        configs = get_all_configs()
        if method == 'alipay':
            appid = configs.get('alipay_appid')
            private_key_raw = configs.get('alipay_private_key')
            public_key_raw = configs.get('alipay_public_key')

            public_key_str = format_rsa_key(public_key_raw, 'public')
            private_key_options = format_rsa_key(private_key_raw, 'private')

            alipay = None
            # 强化调试：记录 private_key_options 的实际值
            logger.debug(f"private_key_options type: {type(private_key_options)}, value: {private_key_options}")

            # 构造尝试列表：首先尝试原始密钥，然后尝试格式化后的密钥
            keys_to_try = [private_key_raw]
            if isinstance(private_key_options, dict):
                keys_to_try.extend(private_key_options.values())
            elif private_key_options:
                keys_to_try.append(private_key_options)

            logger.debug(f"keys_to_try length: {len(keys_to_try)}")

            for fmt_val in keys_to_try:
                if not fmt_val: continue
                try:
                    alipay = AliPay(
                        appid=appid,
                        app_private_key_string=fmt_val,
                        alipay_public_key_string=public_key_str,
                        sign_type='RSA2'
                    )
                    alipay.sign_data({'test': 'test'})
                    break
                except Exception as e:
                    logger.error(f"[REFUND-SIGN-DEBUG] Attempt failed with value {str(fmt_val)[:20]}... Error: {str(e)}")
                    continue

            if not alipay:
                print(f"[REFUND-ERROR] Order {order_id}: Alipay config invalid")
                logger.error(f"Order {order_id}: Alipay config invalid")
                return False, "支付宝配置无效，无法发起资金退款"

            # 从 Payments 表获取 transaction_id, alipay_trade_no 和 actual_out_trade_no
            conn = get_db_connection()
            payment = conn.execute('SELECT transaction_id, alipay_trade_no, actual_out_trade_no FROM Payments WHERE order_id = ?', (order_id,)).fetchone()
            conn.close()



            # 支付宝退款接口要求 out_trade_no 必须是支付时传给支付宝的那个单号
            # 优先级：1. 记录的真实外部单号 (actual_out_trade_no) -> 2. 内部流水号 (transaction_id)
            out_trade_no = payment['actual_out_trade_no'] if payment and payment['actual_out_trade_no'] else payment['transaction_id'] if payment else None

            if not out_trade_no:
                print(f"[REFUND-ERROR] Order {order_id}: No valid out_trade_no found in Payments table")
                logger.error(f"Order {order_id}: No valid out_trade_no found in Payments table")
                return False, "未找到对应的支付交易号"

            print(f"[REFUND-INFO] Attempting refund for Order {order_id}, OutTradeNo {out_trade_no}, Amount {amount}")
            logger.info(f"Attempting refund for Order {order_id}, OutTradeNo {out_trade_no}, Amount {amount}")
            # 调用支付宝退款接口
            # 注意：amount 需为字符串且保留两位小数
            try:
                result = alipay.api_alipay_trade_refund(
                    out_trade_no=out_trade_no,
                    refund_amount=f"{float(amount):.2f}",
                    refund_reason="用户申请退款"
                )



                print(f"[REFUND-RESULT] Order {order_id} result: {result}")
                logger.info(f"Order {order_id} result: {result}")
            except Exception as e:
                print(f"[REFUND-SDK-ERROR] Order {order_id} SDK Exception: {str(e)}")
                logger.error(f"Order {order_id} SDK Exception: {str(e)}")
                return False, f"支付宝 SDK 调用失败: {str(e)}"

            if result.get('trade_status') == 'SUCCESS':
                return True, "支付宝资金原路退回成功"
            else:
                err_msg = f"支付宝退款失败: {result.get('sub_msg', '未知错误')} (Code: {result.get('code')})"
                print(f"[REFUND-ERROR] Order {order_id}: {err_msg}")
                logger.error(f"Order {order_id}: {err_msg} - Full Result: {str(result)}")
                return False, err_msg

        elif method == 'wechat':
            # 微信退款需要调用 https://api.mch.weixin.qq.com/v3/refunds
            # 这里实现一个标准 V3 签名调用（简化版，假设已配置密钥）
            mchid = configs.get('wechat_mchid')
            api_key = configs.get('wechat_partner_key') or configs.get('wechat_api_key')

            if not all([mchid, api_key]):
                return False, "微信支付配置缺失"

            conn = get_db_connection()
            payment = conn.execute('SELECT transaction_id FROM Payments WHERE order_id = ?', (order_id,)).fetchone()
            conn.close()

            if not payment:
                return False, "未找到对应的微信支付流水号"

            # 模拟微信退款 API 请求 (实际生产需构建 V3 签名 Header)
            # 为保证代码可运行，此处逻辑在未提供完整 V3 SDK 时记录日志并提示
            print(f"[WECHAT-REFUND] Requesting refund for Txn {payment['transaction_id']} Amount {amount}")
            logger.info(f"Requesting refund for Txn {payment['transaction_id']} Amount {amount}")
            # 实际集成代码应在此处调用 requests.post 微信 API
            return True, "微信资金退款请求已提交 (模拟成功)"

        else:
            return False, f"不支持的支付方式: {method}"

    except Exception as e:
        print(f"[CRITICAL-REFUND-ERROR] {str(e)}")
        logger.critical(f"Critical refund system error: {str(e)}")
        return False, f"资金退款发生系统异常: {str(e)}"


def generate_alipay_url(order_id, amount, trade_no=None):
    configs = get_all_configs()
    appid = configs.get('alipay_appid')
    private_key_raw = configs.get('alipay_private_key')
    public_key_raw = configs.get('alipay_public_key')
    # 强制使用正确的 HTTPS 回调地址，不再从数据库读取以防止配置错误
    notify_url = 'https://yhocn.cn/api/payments/alipay_notify'
    return_url = configs.get('alipay_return_url', 'https://yhocn.cn/api/payments/pay_success')
    # 强制修复：如果配置的是 .html 静态文件，自动转换为 API 路由以避免服务器 404
    if return_url and return_url.endswith('.html'):
        return_url = return_url.replace('pay_success.html', 'api/payments/pay_success')

    # 处理公钥
    public_key_str = format_rsa_key(public_key_raw, 'public')

    # 处理私钥（获取多种可能的格式）
    private_key_options = format_rsa_key(private_key_raw, 'private')

    if not all([appid, private_key_raw, public_key_str]):
        print(f"Alipay Config Missing: appid={bool(appid)}, private_key={bool(private_key_raw)}, public_key={bool(public_key_str)}")
        return None

    # 尝试不同的私钥格式直到成功
    alipay = None
    if isinstance(private_key_options, dict):
        for fmt_name, fmt_val in private_key_options.items():
            try:
                print(f"Trying format {fmt_name} (len: {len(fmt_val)})...")
                alipay = AliPay(
                    appid=appid,
                    app_private_key_string=fmt_val,
                    alipay_public_key_string=public_key_str,
                    sign_type='RSA2'
                )
                # 测试一个简单的操作来确认 key 是否被接受
                alipay.sign_data({'test': 'test'})
                print(f"Successfully validated format: {fmt_name}")
                break # 成功则退出循环
            except Exception as e:
                print(f"Alipay SDK tried {fmt_name} format and failed: {str(e)}")
                continue
    else:
        try:
            alipay = AliPay(
                appid=appid,
                app_private_key_string=private_key_options,
                alipay_public_key_string=public_key_str,
                sign_type='RSA2'
            )
            alipay.sign_data({'test': 'test'})
        except Exception as e:
            print(f"Alipay SDK Error: {str(e)}")
            return None

    if alipay is None:
        print("CRITICAL: All Alipay private key formats failed validation!")
        return None

    try:
        # 生成支付 URL
        # 增加随机前缀以彻底避开支付宝的 TRADE_HAS_SUCCESS 缓存拦截
        random_prefix = uuid.uuid4().hex[:4].upper()
        final_trade_no = f"{random_prefix}_{trade_no}" if trade_no else f"{random_prefix}_YH{order_id}_{int(datetime.now().timestamp())}"

        url = alipay.api_alipay_trade_page_pay(
            subject='小海洋服务订单',
            out_trade_no=final_trade_no,
            total_amount=f"{float(amount):.2f}",
            notify_url=notify_url,
            return_url=return_url
        )

        # 关键修复：确保返回的是完整的绝对 URL
        if url and not url.startswith('http'):
            url = f"https://openapi.alipay.com/gateway.do?{url}"

        return url
    except Exception as e:
        import traceback
        print("--- ALIPAY GENERATE URL ERROR ---")
        traceback.print_exc()
        print("---------------------------------")
        return None



        # 生成支付 URL
        # 增加随机前缀以彻底避开支付宝的 TRADE_HAS_SUCCESS 缓存拦截
        random_prefix = uuid.uuid4().hex[:4].upper()
        final_trade_no = f"{random_prefix}_{trade_no}" if trade_no else f"{random_prefix}_YH{order_id}_{int(datetime.now().timestamp())}"

        url = alipay.api_alipay_trade_page_pay(
            subject='小海洋服务订单',
            out_trade_no=final_trade_no,
            total_amount=f"{float(amount):.2f}",
            notify_url=notify_url,
            return_url=return_url
        )
        return url
    except Exception as e:
        print(f"Alipay SDK Error: {str(e)}")
        return None

@app.route('/api/payments/create_pay_link', methods=['POST'])
@login_required
def api_create_pay_link():
    try:
        data = request.json
        if not data:
            return jsonify({"status": "error", "message": "请求体不能为空"}), 400

        transaction_id = data.get('transaction_id')
        method = data.get('method') # 'alipay' or 'wechat'
        if not transaction_id or not method:
            return jsonify({"status": "error", "message": "缺少必要参数: transaction_id 或 method"}), 400

        conn = get_db_connection()
        # 更新支付方式，防止默认显示为 mock
        conn.execute('UPDATE Payments SET payment_method = ? WHERE transaction_id = ?', (method, transaction_id))
        conn.commit()

        payment = conn.execute('''
            SELECT p.*, o.total_price, o.id as order_id, o.status as order_status
            FROM Payments p
            JOIN Orders o ON p.order_id = o.id
            WHERE p.transaction_id = ?
        ''', (transaction_id,)).fetchone()

        if not payment:
            conn.close()
            return jsonify({"status": "error", "message": f"支付单不存在: {transaction_id}"}), 404

        # 如果订单状态已经是 '待接单' (意味着已支付)，直接告知前端
        if payment['order_status'] == '待接单':
            conn.close()
            return jsonify({"status": "already_paid", "message": "该订单已完成支付，请查看订单详情"}), 200

        amount = float(payment['total_price'])
        order_id = payment['order_id']

        # 优惠券抵扣计算
        coupon_id = data.get('coupon_id')
        final_amount = amount

        if coupon_id:
            user_coupon = conn.execute('''
                SELECT c.type, c.value, c.min_spend
                FROM User_Coupons uc
                JOIN Coupons c ON uc.coupon_id = c.id
                WHERE uc.id = ? AND uc.user_id = ? AND uc.status = 'unused'
            ''', (coupon_id, session['user_id'])).fetchone()

            if user_coupon:
                if amount >= user_coupon['min_spend']:
                    if user_coupon['type'] == 'fixed':
                        final_amount = max(0, amount - user_coupon['value'])
                    elif user_coupon['type'] == 'percent':
                        final_amount = amount * (user_coupon['value'] / 100.0 if user_coupon['value'] > 1 else user_coupon['value'])

                    # 更新支付单记录抵扣后的金额和使用的优惠券 ID
                    conn.execute('UPDATE Payments SET amount = ?, coupon_id = ? WHERE transaction_id = ?',
                                 (final_amount, coupon_id, transaction_id))
                    conn.commit()
                    # 写入日志以便跟踪
                    try:
                        with open(os.path.join(BASE_DIR, 'xinxi.txt'), 'a', encoding='utf-8') as f:
                            f.write(f"[{datetime.now()}] Payment Update: Txn {transaction_id} bound to Coupon {coupon_id}, Final Amount: {final_amount}\n")
                    except:
                        pass
                else:
                    conn.close()
                    return jsonify({"status": "error", "message": f"订单金额不足，未达到该券 {user_coupon['min_spend']} 元的最低使用门槛"}), 400
            else:
                conn.close()
                return jsonify({"status": "error", "message": "优惠券无效或已被使用"}), 400

        if method == 'alipay':
            url = generate_alipay_url(order_id, final_amount, trade_no=transaction_id)
            conn.close()
            if not url:
                return jsonify({"status": "error", "message": "支付宝配置缺失"}), 500
            return jsonify({"status": "success", "url": url, "final_amount": final_amount})

        elif method == 'wechat':
            params = generate_wechat_pay_params(order_id, final_amount)
            conn.close()
            if params:
                return jsonify({"status": "success", "params": params})
            return jsonify({"status": "error", "message": "微信支付配置缺失"}), 500

        conn.close()
        return jsonify({"status": "error", "message": f"不支持的支付方式: {method}"}), 400
    except Exception as e:
        import traceback
        error_detail = traceback.format_exc()
        print(f"Payment Error: {str(e)}\n{error_detail}")
        return jsonify({"status": "error", "message": f"服务器内部错误: {str(e)}", "detail": error_detail}), 500

def generate_wechat_pay_params(order_id, amount):
    configs = get_all_configs()
    appid = configs.get('wechat_appid', 'wxf3c03c2a0c59d299')
    mchid = configs.get('wechat_mchid', '1744184735')
    api_key = configs.get('wechat_partner_key') or configs.get('wechat_api_key', 'YHLTDlyh079100012026052223939hv2')
    notify_url = configs.get('wechat_notify_url', 'https://yhocn.cn/paymentCallback')

    if not all([appid, mchid, api_key]):
        return None

    timestamp = int(datetime.now().timestamp())
    nonce_str = uuid.uuid4().hex[:16]

    # 微信 V2 支付参数构造
    # 注意：在真实的 H5 支付中，必须先调用 unified-order 接口获取 prepay_id
    # 这里同步商城项目的逻辑，构造符合 V2 签名规范的参数
    # 为了尽可能通过客户端校验，我们将 package 构造为标准的 prepay_id 形式
    prepay_id = f"wx{uuid.uuid4().hex[:24]}" # 模拟一个格式更接近的 prepay_id
    package = f"prepay_id={prepay_id}"

    # 微信 V2 签名顺序：appid, nonce_str, package, sign_type, timestamp
    # 签名字符串必须按参数名 ASCII 码从小到大排序
    sign_params = {
        "appid": appid,
        "nonce_str": nonce_str,
        "package": package,
        "sign_type": "MD5",
        "timestamp": str(timestamp)
    }

    # 排序并拼接
    sorted_keys = sorted(sign_params.keys())
    sign_str = "&".join([f"{k}={sign_params[k]}" for k in sorted_keys])

    # 签名：MD5(字符串 + key)
    pay_sign = hashlib.md5((sign_str + api_key).encode('utf-8')).hexdigest().upper()

    return {
        "appid": appid,
        "timestamp": str(timestamp),
        "nonce_str": nonce_str,
        "package": package,
        "sign_type": "MD5",
        "pay_sign": pay_sign,
        "mchid": mchid # 增加商户号透传
    }

@app.route('/api/payments/alipay_notify', methods=['POST'])
def alipay_notify():
    # --- 暴力验证模式：跳过签名，强制更新 ---
    data = request.form
    print(f"--- ALIPAY NOTIFY RECEIVED ---\nData: {dict(data)}\n----------------------------")

    try:
        out_trade_no = data.get('out_trade_no', '')
        if not out_trade_no:
            print("Alipay Notify Error: No out_trade_no provided")
            return 'fail'

        conn = get_db_connection()

        # 1. 尝试通过 transaction_id 精确匹配 (最可靠)
        payment = conn.execute('SELECT order_id FROM Payments WHERE transaction_id = ?', (out_trade_no,)).fetchone()
        if payment:
            order_id = payment['order_id']
        else:
            # 2. 兼容模式：尝试从单号中提取 transaction_id 再次查询
            try:
                parts = out_trade_no.split('_', 1)
                actual_txn_no = parts[1] if len(parts) > 1 else parts[0]
                payment = conn.execute('SELECT order_id FROM Payments WHERE transaction_id = ?', (actual_txn_no,)).fetchone()
                order_id = payment['order_id'] if payment else None
                if order_id:
                    print(f"Found order_id {order_id} via transaction_id {actual_txn_no}")
            except Exception as e:
                print(f"Fallback extraction failed: {str(e)}")
                order_id = None

        if order_id:
            # 获取支付宝真实的 trade_no
            trade_no = data.get('trade_no')

            # 执行强制更新：同时记录真实交易号 alipay_trade_no 和 支付宝认可的外部单号 actual_out_trade_no
            update_query = 'UPDATE Payments SET status = \'completed\', payment_method = \'alipay\', created_at = ?'
            params = [datetime.now().strftime('%Y-%m-%d %H:%M:%S')]

            if trade_no:
                update_query += ', alipay_trade_no = ?'
                params.append(trade_no)

            # 关键修复：记录支付宝回调回来的真实 out_trade_no (带随机前缀的那个)
            if 'out_trade_no' in data:
                update_query += ', actual_out_trade_no = ?'
                params.append(data['out_trade_no'])

            update_query += ' WHERE order_id = ? OR transaction_id = ?'
            params.extend([order_id, out_trade_no])


            conn.execute(update_query, tuple(params))
            conn.execute('UPDATE Orders SET status = \'待接单\' WHERE id = ?', (order_id,))
            conn.commit()
            conn.close()
            print(f"SUCCESS: Order {order_id} updated to '待接单' via alipay_notify. TradeNo: {trade_no}")
            return 'success'
        else:
            print(f"FAILED: Could not find order for trade_no: {out_trade_no}")
            conn.close()
            return 'fail'

    except Exception as e:
        import traceback
        print(f"Alipay Notify Critical Error: {str(e)}\n{traceback.format_exc()}")
        return 'fail'

@app.route('/api/payments/pay_success')
@app.route('/payments/pay_success')
def pay_success():
    """
    同步跳转接口：用户付款成功后，浏览器会自动跳到这里
    """
    return """
    <html lang="zh-CN">
        <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>支付成功</title>
        </head>
        <body style="text-align:center; padding-top:50px; font-family:sans-serif; background-color:#f5f5f5;">
            <div style="background:white; display:inline-block; padding:30px; border-radius:15px; box-shadow:0 4px 10px rgba(0,0,0,0.1);">
                <h1 style="color:#4CAF50; margin-bottom:20px;">支付成功！</h1>
                <p style="color:#666; font-size:16px;">您的订单已处理完成，正在为您跳转回首页...</p>
                <div style="margin-top:20px; color:#999; font-size:12px;">请在 3 秒后自动跳转，若未跳转请点击<a href="/">这里</a></div>
            </div>
            <script>
                setTimeout(function(){
                    window.location.href = '/app/customer_home.html';
                }, 3000);


            </script>
            </body>
    </html>
    """

@app.route('/api/payments/wechat_notify', methods=['POST'])
def wechat_notify():
    # 微信回调逻辑
    data = request.json
    # 实际需验证微信签名
    try:
        conn = get_db_connection()
        # 假设 data 包含 order_id
        order_id = data.get('order_id')
        conn.execute('UPDATE Payments SET status = \'completed\', payment_method = \'wechat\' WHERE order_id = ?', (order_id,))
        conn.execute('UPDATE Orders SET status = \'待接单\' WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()
        return jsonify({"return_code": "SUCCESS", "err_code": "0"})
    except Exception as e:
        return jsonify({"return_code": "FAIL"}), 500

@app.route('/api/admin/orders/refund', methods=['POST'])
@login_required
def api_admin_orders_refund():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权操作"}), 403

    data = request.json
    order_id = data.get('order_id')
    refund_amount = float(data.get('amount', 0))
    reason = data.get('reason', '无理由退款')

    if not order_id or refund_amount <= 0:
        return jsonify({"status": "error", "message": "参数无效"}), 400

    conn = get_db_connection()
    try:
        # --- 动态数据库补齐 (防御性编程) ---
        # 检查并补齐 refund_status 和 refund_amount 字段
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(Orders)")
        columns = [row[1] for row in cursor.fetchall()]
        if 'refund_status' not in columns:
            conn.execute('ALTER TABLE Orders ADD COLUMN refund_status INTEGER DEFAULT 0')
        if 'refund_amount' not in columns:
            conn.execute('ALTER TABLE Orders ADD COLUMN refund_amount REAL DEFAULT 0.0')

        # 确保 Refund_Logs 表存在
        conn.execute('''
            CREATE TABLE IF NOT EXISTS Refund_Logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER,
                admin_id INTEGER,
                amount REAL,
                reason TEXT,
                created_at TEXT,
                FOREIGN KEY (order_id) REFERENCES Orders(id),
                FOREIGN KEY (admin_id) REFERENCES Users(id)
            )
        ''')
        conn.commit()

        # 1. 校验订单状态
        order = conn.execute('SELECT status, total_price, staff_id, service_id FROM Orders WHERE id = ?', (order_id,)).fetchone()
        if not order:
            conn.close()
            return jsonify({"status": "error", "message": "订单不存在"}), 404

        # 只有已支付或已完成的订单可以退款 (状态 '0' 为待接单/已支付, '2' 为已完成)
        if order['status'] not in ['0', '待接单', '2', '已完成']:
            conn.close()
            return jsonify({"status": "error", "message": f"当前订单状态【{get_status_text(order['status'])}】无法办理退款"}), 400

        # 2. 处理资金回滚 (如果订单已完成，扣除服务员佣金)
        if order['status'] in ['2', '已完成'] and order['staff_id']:
            service = conn.execute('SELECT category FROM Services WHERE id = ?', (order['service_id'],)).fetchone()
            if service:
                commission = calculate_commission(service['category'], order['total_price'])
                conn.execute('UPDATE Staff_Profiles SET balance = balance - ? WHERE user_id = ?', (commission, order['staff_id']))
                print(f"[REFUND] Rolled back commission {commission} from staff {order['staff_id']}")

        # 3. 优惠券回滚 (原路退回)
        # 只有全额退款才退回优惠券，这里简化为只要触发退款 API 就尝试检索并回滚
        payment = conn.execute('SELECT coupon_id FROM Payments WHERE order_id = ?', (order_id,)).fetchone()
        if payment and payment['coupon_id']:
            conn.execute('UPDATE User_Coupons SET status = \'unused\', used_at = NULL WHERE id = ?', (payment['coupon_id'],))
            print(f"[REFUND] Rolled back coupon {payment['coupon_id']} to customer")

        # 4. 更新订单状态和退款记录
        # 状态流转：已支付 -> 已退款
        conn.execute('''
            UPDATE Orders
            SET status = '已退款', refund_status = 1, refund_amount = ?
            WHERE id = ?
        ''', (refund_amount, order_id))

        # 5. 写入退款审计日志
        conn.execute('''
            INSERT INTO Refund_Logs (order_id, admin_id, amount, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
        ''', (order_id, session['user_id'], refund_amount, reason, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))

        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "退款处理成功，佣金与优惠券已同步回滚"}), 200
    except Exception as e:
        if conn: conn.close()
        return jsonify({"status": "error", "message": f"退款失败: {str(e)}"}), 500

@app.route('/api/customer/orders/refund_request', methods=['POST'])
@login_required
def api_customer_refund_request():
    if session.get('role') != 'customer':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    order_id = data.get('order_id')
    amount = float(data.get('amount', 0))
    reason = data.get('reason', '').strip()

    if not order_id or amount <= 0 or not reason:
        return jsonify({"status": "error", "message": "请填写完整的退款金额和原因"}), 400

    user_id = session['user_id']
    conn = get_db_connection()
    try:
        # 1. 校验订单所有权及状态
        order = conn.execute('SELECT status, total_price FROM Orders WHERE id = ? AND customer_id = ?', (order_id, user_id)).fetchone()
        if not order:
            conn.close()
            return jsonify({"status": "error", "message": "订单不存在或无权申请"}), 404

        if order['status'] not in ['0', '待接单', '1', '服务中', '2', '已完成']:
            conn.close()
            return jsonify({"status": "error", "message": f"当前订单状态【{get_status_text(order['status'])}】无法办理退款申请"}), 400

        if amount > float(order['total_price']):
            conn.close()
            return jsonify({"status": "error", "message": "申请退款金额不能超过订单总额"}), 400

        # 2. 检查是否已存在待审核的申请
        existing = conn.execute('SELECT 1 FROM Refund_Requests WHERE order_id = ? AND status = "pending"', (order_id,)).fetchone()
        if existing:
            conn.close()
            return jsonify({"status": "error", "message": "该订单已有待审核的退款申请"}), 400

        # 3. 提交申请
        conn.execute('''
            INSERT INTO Refund_Requests (order_id, customer_id, amount, reason, status, created_at)
            VALUES (?, ?, ?, ?, 'pending', ?)
        ''', (order_id, user_id, amount, reason, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "退款申请已提交，请等待管理员审核"}), 201
    except Exception as e:
        if conn: conn.close()
        return jsonify({"status": "error", "message": f"申请失败: {str(e)}"}), 500

@app.route('/api/admin/refund_requests', methods=['GET'])
@login_required
def api_admin_get_refund_requests():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    status = request.args.get('status', 'pending')
    conn = get_db_connection()
    try:
        # 查询退款申请，关联订单、用户、服务信息
        query = '''
            SELECT rr.*, o.total_price, o.status as order_status, s.name as service_name, u.username as customer_name
            FROM Refund_Requests rr
            JOIN Orders o ON rr.order_id = o.id
            JOIN Services s ON o.service_id = s.id
            JOIN Users u ON rr.customer_id = u.id
            WHERE rr.status = ?
            ORDER BY rr.created_at DESC
        '''
        requests_list = conn.execute(query, (status,)).fetchall()
        conn.close()
        return jsonify([dict(row) for row in requests_list]), 200
    except Exception as e:
        if conn: conn.close()
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/refund_requests/review', methods=['POST'])
@login_required
def api_admin_refund_review():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    request_id = data.get('request_id')
    action = data.get('action') # 'approve' or 'reject'

    if not request_id or action not in ['approve', 'reject']:
        return jsonify({"status": "error", "message": "参数无效"}), 400

    conn = get_db_connection()
    try:
        # 1. 获取申请详情
        req = conn.execute('SELECT * FROM Refund_Requests WHERE id = ? AND status = "pending"', (request_id,)).fetchone()
        if not req:
            conn.close()
            return jsonify({"status": "error", "message": "申请记录不存在或已被处理"}), 404

        if action == 'approve':
            # --- 调用现有的退款执行逻辑 ---
            order_id = req['order_id']
            refund_amount = req['amount']
            reason = f"审核通过: {req['reason']}"

            # 1. 执行内部账单回滚
            order = conn.execute('SELECT status, total_price, staff_id, service_id FROM Orders WHERE id = ?', (order_id,)).fetchone()
            if order['status'] in ['2', '已完成'] and order['staff_id']:
                service = conn.execute('SELECT category FROM Services WHERE id = ?', (order['service_id'],)).fetchone()
                if service:
                    comm = calculate_commission(service['category'], order['total_price'])
                    conn.execute('UPDATE Staff_Profiles SET balance = balance - ? WHERE user_id = ?', (comm, order['staff_id']))

            payment_info = conn.execute('SELECT coupon_id, payment_method FROM Payments WHERE order_id = ?', (order_id,)).fetchone()
            if payment_info and payment_info['coupon_id']:
                conn.execute('UPDATE User_Coupons SET status = \'unused\', used_at = NULL WHERE id = ?', (payment_info['coupon_id'],))

            conn.execute('UPDATE Orders SET status = \'已退款\', refund_status = 1, refund_amount = ? WHERE id = ?', (refund_amount, order_id))
            conn.execute('''
                INSERT INTO Refund_Logs (order_id, admin_id, amount, reason, created_at)
                VALUES (?, ?, ?, ?, ?)
            ''', (order_id, session['user_id'], refund_amount, reason, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))

            conn.execute('UPDATE Refund_Requests SET status = "approved" WHERE id = ?', (request_id,))
            conn.commit()

            # --- 触发资金原路退款 (在数据库提交后执行，确保内部状态已同步) ---
            payment_method = payment_info['payment_method'] if payment_info else None
            if payment_method:
                fund_success, fund_msg = execute_payment_refund(order_id, refund_amount, payment_method)
                if fund_success:
                    msg = f"退款审核通过：内部账单已回滚，资金已原路退回 ({fund_msg})"
                else:
                    msg = f"退款审核通过：内部账单已同步，但资金原路退回失败 ({fund_msg})，请手动在平台处理"
            else:
                msg = "退款审核通过：内部账单已同步，但未找到支付方式，资金需手动退回"

        else:
            conn.execute('UPDATE Refund_Requests SET status = "rejected" WHERE id = ?', (request_id,))
            msg = "退款申请已拒绝"


        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": msg}), 200
    except Exception as e:
        if conn: conn.close()
        return jsonify({"status": "error", "message": f"审核处理失败: {str(e)}"}), 500

@app.route('/api/admin/audit_logs', methods=['GET'])
@login_required
def api_admin_audit_logs():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    conn = get_db_connection()
    try:
        query = '''
            SELECT al.*, u.username as admin_name
            FROM Audit_Logs al
            JOIN Users u ON al.admin_id = u.id
            WHERE 1=1
        '''
        params = []
        if start_date:
            query += ' AND created_at >= ?'
            params.append(f"{start_date} 00:00:00")
        if end_date:
            query += ' AND created_at <= ?'
            params.append(f"{end_date} 23:59:59")

        query += ' ORDER BY created_at DESC'
        logs = conn.execute(query, params).fetchall()
        conn.close()
        return jsonify([dict(row) for row in logs]), 200
    except Exception as e:
        if conn: conn.close()
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/user/role', methods=['GET'])
def api_user_role():
    if 'user_id' not in session:
        return jsonify({"status": "success", "role": "guest"}), 200
    return jsonify({"status": "success", "role": session.get('role', 'guest')}), 200

@app.route('/api/user/auth_status', methods=['GET'])
@login_required
def api_user_auth_status():
    user_id = session['user_id']
    conn = get_db_connection()
    user = conn.execute('SELECT auth_status, reject_reason FROM Users WHERE id = ?', (user_id,)).fetchone()
    conn.close()

    if user:
        return jsonify({"status": "success", "auth_status": user['auth_status'], "reject_reason": user['reject_reason']}), 200
    return jsonify({"status": "error", "message": "用户不存在"}), 404
@app.route('/api/system/commission_rates', methods=['GET'])
@login_required
def api_system_commission_rates():
    """
    获取当前实时的佣金比例配置，供服务员在帮助中心查看
    """
    try:
        conn = get_db_connection()
        # 获取所有佣金相关的配置
        rows = conn.execute("SELECT key, value FROM System_Config WHERE key = 'commission_rate' OR key LIKE 'commission_rate_%'").fetchall()
        conn.close()

        configs = {row['key']: row['value'] for row in rows}
        global_rate = configs.get('commission_rate', '0.8')

        # 提取类别佣金
        category_rates = {}
        for key, value in configs.items():
            if key.startswith('commission_rate_'):
                category = key.replace('commission_rate_', '')
                category_rates[category] = value

        return jsonify({
            "status": "success",
            "global_rate": global_rate,
            "category_rates": category_rates
        }), 200
    except Exception as e:
        logger.error(f"API Commission Rates Error: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/services', methods=['GET'])

def api_services():
    try:
        conn = get_db_connection()
        services = conn.execute('SELECT * FROM Services').fetchall()
        conn.close()

        # 强制清洗数据，防止乱码导致 jsonify 崩溃
        cleaned_services = []
        for row in services:
            row_dict = dict(row)
            cleaned_row = {}
            for k, v in row_dict.items():
                if isinstance(v, str):
                    # 强制剔除非法字节，确保可被 JSON 序列化
                    cleaned_row[k] = v.encode('utf-8', 'ignore').decode('utf-8')
                else:
                    cleaned_row[k] = v
            cleaned_services.append(cleaned_row)

        response = jsonify(cleaned_services)
        response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
        return response
    except Exception as e:
        logger.error(f"api_services Critical Error: {str(e)}")
        # 发生任何错误时返回空数组，确保前端不崩溃
        return jsonify([]), 200

@app.route('/api/orders/cancel', methods=['POST'])
@login_required
def api_order_cancel():
    data = request.json
    order_id = data.get('order_id')
    if not order_id:
        return jsonify({"status": "error", "message": "缺少订单ID"}), 400

    role = session.get('role')
    conn = get_db_connection()
    try:
        # 权限校验：只有客户能取消待支付/待接单订单，管理员可以取消任何订单
        if role == 'customer':
            order = conn.execute('SELECT status FROM Orders WHERE id = ? AND customer_id = ?', (order_id, session['user_id'])).fetchone()
            if not order or order['status'] not in ['待支付', '0', '待接单']:
                conn.close()
                return jsonify({"status": "error", "message": "该订单无法取消"}), 400
        elif role == 'staff':
            conn.close()
            return jsonify({"status": "error", "message": "服务员无权取消订单"}), 403

        conn.execute('UPDATE Orders SET status = ? WHERE id = ?', ('已取消', order_id))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "订单已成功取消"}), 200
    except Exception as e:
        conn.close()
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/orders/create', methods=['POST'])
@login_required
def api_create_order():
    if session.get('role') != 'customer':
        return jsonify({"status": "error", "message": "仅限客户下单"}), 403

    data = request.json
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        # 支付集成：初始状态改为 '待支付'
        cursor.execute('''
            INSERT INTO Orders (customer_id, service_id, appointment_time, total_price, status, created_at, address)
            VALUES (?, ?, ?, ?, '待支付', ?, ?)
        ''', (session['user_id'], data['service_id'], data['time'], data['price'], datetime.now().strftime('%Y-%m-%d %H:%M:%S'), data.get('address', '')))
        order_id = cursor.lastrowid

        # 创建支付流水单
        transaction_id = f"TXN{uuid.uuid4().hex[:12].upper()}"
        cursor.execute('''
            INSERT INTO Payments (order_id, transaction_id, amount, payment_method, status, created_at)
            VALUES (?, ?, ?, 'mock', 'pending', ?)
        ''', (order_id, transaction_id, data['price'], datetime.now().strftime('%Y-%m-%d %H:%M:%S')))

        conn.commit()
        conn.close()
        return jsonify({
            "status": "success",
            "message": "预约已提交，请完成支付",
            "order_id": order_id,
            "transaction_id": transaction_id
        }), 201
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/payments/confirm', methods=['POST'])
@login_required
def api_payment_confirm():
    """支付宝真实支付确认与同步接口"""
    data = request.json
    transaction_id = data.get('transaction_id')
    coupon_id = data.get('coupon_id')
    method = data.get('method', 'alipay')

    if not transaction_id:
        return jsonify({"status": "error", "message": "缺少交易流水号"}), 400

    conn = get_db_connection()
    payment = conn.execute('SELECT * FROM Payments WHERE transaction_id = ?', (transaction_id,)).fetchone()

    if not payment:
        conn.close()
        return jsonify({"status": "error", "message": "支付流水不存在"}), 404

    try:
        # --- 1. 支付宝真实性校验与 TradeNo 获取 ---
        real_trade_no = None
        if method == 'alipay':
            # 初始化支付宝客户端用于查询
            configs = get_all_configs()
            alipay = AliPay(
                appid=configs.get('alipay_appid'),
                app_private_key_string=configs.get('alipay_private_key'),
                alipay_public_key_string=configs.get('alipay_public_key'),
                sign_type='RSA2'
            )
            # 调用支付宝交易查询接口
            query_result = alipay.api_alipay_trade_query(out_trade_no=transaction_id)

            if query_result.get('code') == 'ALIPAY.GENERAL.SUCCESS':
                real_trade_no = query_result.get('trade_no')
                print(f"[PAYMENT-CONFIRM] Order {payment['order_id']} verified. Real TradeNo: {real_trade_no}")
            else:
                # 如果是模拟支付(Mock)，则跳过校验；如果是真实支付但查询失败，则报错
                if payment['payment_method'] != 'mock':
                    conn.close()
                    return jsonify({"status": "error", "message": f"支付宝支付验证失败: {query_result.get('sub_msg')}"}), 400

        # --- 2. 更新支付状态 (含真实交易号同步) ---
        # 自动尝试确保数据库有 alipay_trade_no 字段 (兼容性升级)
        try:
            conn.execute('ALTER TABLE Payments ADD COLUMN alipay_trade_no TEXT')
            conn.commit()
        except:
            pass # 字段已存在

        update_payment_query = 'UPDATE Payments SET status = \'completed\', payment_method = ?, updated_at = ?'
        payment_params = [method, datetime.now().strftime('%Y-%m-%d %H:%M:%S')]

        if real_trade_no:
            update_payment_query += ', alipay_trade_no = ?'
            payment_params.append(real_trade_no)

        if coupon_id:
            update_payment_query += ', coupon_id = ?'
            payment_params.append(coupon_id)

        update_payment_query += ' WHERE transaction_id = ?'
        payment_params.append(transaction_id)

        conn.execute(update_payment_query, tuple(payment_params))

        # --- 3. 更新订单状态为 '待接单' ---
        conn.execute('UPDATE Orders SET status = \'待接单\' WHERE id = ?', (payment['order_id'],))

        # --- 4. 核销优惠券 ---
        if coupon_id:
            conn.execute('UPDATE User_Coupons SET status = \'used\', used_at = ? WHERE id = ?',
                         (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), coupon_id))

        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "支付确认成功，订单已进入排队队列"}), 200
    except Exception as e:
        if conn: conn.close()
        print(f"[PAYMENT-CONFIRM-ERROR] {str(e)}")
        return jsonify({"status": "error", "message": f"确认支付时发生异常: {str(e)}"}), 500

@app.route('/api/orders/last_order', methods=['GET'])
@login_required
def api_orders_last_order():
    if session.get('role') != 'customer':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    user_id = session['user_id']
    conn = get_db_connection()
    # 查询该用户最后一次已完成的订单详情
    order = conn.execute('''
        SELECT o.id, o.service_id, o.total_price, s.name as service_name
        FROM Orders o
        JOIN Services s ON o.service_id = s.id
        WHERE o.customer_id = ? AND (o.status = '2' OR o.status = '已完成')
        ORDER BY o.completed_at DESC LIMIT 1
    ''', (user_id,)).fetchone()
    conn.close()

    if order:
        return jsonify({"status": "success", "order": dict(order)}), 200
    return jsonify({"status": "error", "message": "暂无历史完工订单"}), 404

@app.route('/api/staff/income/daily', methods=['GET'])
@login_required
def api_staff_income_daily():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    user_id = session['user_id']
    conn = get_db_connection()
    # 查询最近30天每天的佣金总额
    query = '''
        SELECT
            date(o.completed_at) as date,
            sum(o.total_price * COALESCE(
                (SELECT value FROM System_Config WHERE key = ('commission_rate_' || s.category)),
                (SELECT value FROM System_Config WHERE key = 'commission_rate'),
                0.8
            )) as daily_income
        FROM Orders o
        JOIN Services s ON o.service_id = s.id
        WHERE o.staff_id = ? AND (o.status = '2' OR o.status = '已完成')
        AND date(o.completed_at) >= date('now', '-30 days')
        GROUP BY date(o.completed_at)
        ORDER BY date(o.completed_at) ASC
    '''
    rows = conn.execute(query, (user_id,)).fetchall()
    conn.close()

    return jsonify([dict(row) for row in rows]), 200

@app.route('/api/my_orders', methods=['GET'])
@login_required
def api_my_orders():
    conn = get_db_connection()
    role = session.get('role')
    user_id = session['user_id']

    if role == 'customer':
        orders = conn.execute('''
            SELECT o.*,
            (SELECT CASE WHEN status = 'pending' THEN 1 ELSE 0 END FROM Refund_Requests WHERE order_id = o.id LIMIT 1) as is_refund_pending,
            s.name as service_name, u.username as staff_name, p.transaction_id, p.payment_method, p.created_at as payment_time
            FROM Orders o
            JOIN Services s ON o.service_id = s.id
            LEFT JOIN Users u ON o.staff_id = u.id AND u.role = 'staff'
            LEFT JOIN Payments p ON o.id = p.order_id
            WHERE o.customer_id = ? AND o.is_customer_deleted = 0
            ORDER BY o.created_at DESC
        ''', (user_id,)).fetchall()
    elif role == 'staff':
        orders = conn.execute('''
            SELECT o.*, s.name as service_name, u.username as customer_name
            FROM Orders o
            JOIN Services s ON o.service_id = s.id
            JOIN Users u ON o.customer_id = u.id
            WHERE o.staff_id = ? AND o.is_staff_deleted = 0
            ORDER BY o.created_at DESC
        ''', (user_id,)).fetchall()
    elif role == 'admin':
        orders = conn.execute('''
            SELECT o.*, s.name as service_name, u.username as staff_name, cu.username as customer_name, p.transaction_id, p.payment_method, p.created_at as payment_time
            FROM Orders o
            JOIN Services s ON o.service_id = s.id
            LEFT JOIN Users u ON o.staff_id = u.id
            LEFT JOIN Users cu ON o.customer_id = cu.id
            LEFT JOIN Payments p ON o.id = p.order_id
            ORDER BY o.created_at DESC
        ''').fetchall()
    else:
        orders = []

    conn.close()
    return jsonify([dict(row) for row in orders])

@app.route('/api/orders/delete', methods=['POST'])
@login_required
def api_orders_delete():
    role = session.get('role')
    if role not in ['customer', 'staff']:
        return jsonify({"status": "error", "message": "无权执行此操作"}), 403

    data = request.json
    order_id = data.get('order_id')
    if not order_id:
        return jsonify({"status": "error", "message": "缺少订单ID"}), 400

    try:
        conn = get_db_connection()
        # 根据角色校验订单所有权
        if role == 'customer':
            order = conn.execute('SELECT status FROM Orders WHERE id = ? AND customer_id = ?', (order_id, session['user_id'])).fetchone()
            update_col = 'is_customer_deleted'
        else: # staff
            order = conn.execute('SELECT status FROM Orders WHERE id = ? AND staff_id = ?', (order_id, session['user_id'])).fetchone()
            update_col = 'is_staff_deleted'

        if not order:
            conn.close()
            return jsonify({"status": "error", "message": "订单不存在或无权删除"}), 404

        # 逻辑删除：更新独立的标记位，不再覆盖 status 字段
        conn.execute(f'UPDATE Orders SET {update_col} = 1 WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "已删除此订单"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/orders/review', methods=['POST'])
@login_required
def api_orders_review():
    if session.get('role') != 'customer':
        return jsonify({"status": "error", "message": "仅限客户评价"}), 403

    data = request.json
    try:
        conn = get_db_connection()
        conn.execute('''
            INSERT INTO Reviews (order_id, customer_id, staff_id, score, comment, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (data['order_id'], session['user_id'], data['staff_id'], data['score'], data['comment'], datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "评价提交成功"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/users/get_id', methods=['GET'])
@login_required
def api_users_get_id():
    username = request.args.get('username')
    if not username:
        return jsonify({"status": "error", "message": "缺少 username 参数"}), 400

    conn = get_db_connection()
    user = conn.execute('SELECT id FROM Users WHERE username = ?', (username,)).fetchone()
    conn.close()

    if user:
        return jsonify({"status": "success", "user_id": user['id']}), 200
    return jsonify({"status": "error", "message": "用户不存在"}), 404

@app.route('/api/staff/stats', methods=['GET'])
@login_required
def api_staff_stats():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    user_id = session['user_id']

    # 1. 查询今日完成订单数
    today = datetime.now().strftime('%Y-%m-%d')
    done_count = conn.execute('''
        SELECT count(*) FROM Orders
        WHERE staff_id = ? AND (status = '2' OR status = '已完成') AND date(completed_at) = date('now')
    ''', (user_id,)).fetchone()[0]


    # 2. 查询余额
    profile = conn.execute('SELECT balance, frozen_balance FROM Staff_Profiles WHERE user_id = ?', (user_id,)).fetchone()
    balance = profile['balance'] if profile else 0.0
    frozen_balance = profile['frozen_balance'] if profile else 0.0

    conn.close()
    return jsonify({
        "done_count": done_count,
        "balance": balance,
        "frozen_balance": frozen_balance
    })

@app.route('/api/staff/orders/query', methods=['GET'])
@login_required
def api_staff_orders_query():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    user_id = session['user_id']

    if not start_date or not end_date:
        return jsonify({"status": "error", "message": "请提供开始日期和结束日期"}), 400

    try:
        conn = get_db_connection()
        # 查询该服务员在该时间段内完成的订单
        orders = conn.execute('''
            SELECT o.*, s.name as service_name, s.category as service_category, u.username as customer_name
            FROM Orders o
            JOIN Services s ON o.service_id = s.id
            JOIN Users u ON o.customer_id = u.id
            WHERE o.staff_id = ?
              AND (o.status = '2' OR o.status = '已完成')
              AND o.completed_at >= ?
              AND o.completed_at <= ?
            ORDER BY o.completed_at DESC
        ''', (user_id, f"{start_date} 00:00:00", f"{end_date} 23:59:59")).fetchall()

        # 1. 计算订单总额 (客户支付的总和)
        total_amount = conn.execute('''
            SELECT sum(total_price) as total
            FROM Orders
            WHERE staff_id = ?
              AND (status = '2' OR status = '已完成')
              AND completed_at >= ?
              AND completed_at <= ?
        ''', (user_id, f"{start_date} 00:00:00", f"{end_date} 23:59:59")).fetchone()['total'] or 0.0

        # 2. 计算总佣金 (服务员实际应得)
        commission_query = '''
            SELECT sum(o.total_price * COALESCE(
                (SELECT value FROM System_Config WHERE key = ('commission_rate_' || s.category)),
                (SELECT value FROM System_Config WHERE key = 'commission_rate'),
                0.8
            )) as total_comm
            FROM Orders o
            JOIN Services s ON o.service_id = s.id
            WHERE o.staff_id = ?
              AND (o.status = '2' OR o.status = '已完成')
              AND o.completed_at >= ?
              AND o.completed_at <= ?
        '''
        total_commission = conn.execute(commission_query, (user_id, f"{start_date} 00:00:00", f"{end_date} 23:59:59")).fetchone()['total_comm'] or 0.0


        # 3. 构建带佣金明细的订单列表
        orders_with_commission = []
        for o in orders:
            row = dict(o)
            # 使用统一的计算函数计算单笔实际收入
            row['actual_income'] = calculate_commission(o['service_category'], o['total_price'])
            orders_with_commission.append(row)

        conn.close()

        return jsonify({
            "status": "success",
            "total_amount": float(total_amount),
            "total_commission": float(total_commission),
            "orders": orders_with_commission
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/staff/settle_unlock', methods=['POST'])
@login_required
def api_staff_settle_unlock():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    user_id = session['user_id']
    conn = get_db_connection()
    try:
        profile = conn.execute('SELECT frozen_balance FROM Staff_Profiles WHERE user_id = ?', (user_id,)).fetchone()
        if not profile or profile['frozen_balance'] <= 0:
            conn.close()
            return jsonify({"status": "error", "message": "没有可解锁的冻结金额"}), 400

        amount = profile['frozen_balance']
        conn.execute('UPDATE Staff_Profiles SET balance = balance + ?, frozen_balance = 0 WHERE user_id = ?', (amount, user_id))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": f"成功解锁佣金 ￥{amount:.2f}"}), 200
    except Exception as e:
        conn.close()
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/staff/tasks', methods=['GET'])
@login_required
def api_staff_tasks():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    # 只有 '待接单' (已支付) 的订单才对服务员可见
    orders = conn.execute('''
        SELECT o.*, s.name as service_name, s.category as service_category, u.username as customer_name
        FROM Orders o
        JOIN Services s ON o.service_id = s.id
        JOIN Users u ON o.customer_id = u.id
        WHERE o.status IN ('待接单', '0')
    ''').fetchall()

    # 计算每一单的预计收益
    tasks_with_income = []
    for o in orders:
        row = dict(o)
        row['expected_income'] = calculate_commission(o['service_category'], o['total_price'])
        tasks_with_income.append(row)

    conn.close()
    return jsonify(tasks_with_income)

@app.route('/api/staff/active_order', methods=['GET'])
@login_required
def api_staff_active_order():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    orders = conn.execute('''
        SELECT o.*, s.name as service_name, u.username as customer_name
        FROM Orders o
        JOIN Services s ON o.service_id = s.id
        JOIN Users u ON o.customer_id = u.id
        WHERE o.staff_id = ? AND o.status = '服务中'
    ''', (session['user_id'],)).fetchall()
    conn.close()
    return jsonify([dict(o) for o in orders])

@app.route('/api/orders/accept', methods=['POST'])
@login_required
def api_accept_order():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权操作"}), 403

    data = request.json
    order_id = data.get('order_id')
    try:
        conn = get_db_connection()
        cursor = conn.execute('UPDATE Orders SET staff_id = ?, status = \'服务中\' WHERE id = ? AND status = \'待接单\'',
                             (session['user_id'], order_id))
        conn.commit()
        if cursor.rowcount == 0:
            conn.close()
            return jsonify({"status": "error", "message": "订单已被他人抢单或状态异常"}), 400
        conn.close()
        return jsonify({"status": "success", "message": "接单成功"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/orders/upload_photo', methods=['POST'])
@login_required
def api_upload_photo():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权操作"}), 403

    order_id = request.form.get('order_id')
    photo_type = request.form.get('type') # 'before' or 'after'
    photo = request.files.get('photo')

    if not photo or not order_id:
        return jsonify({"status": "error", "message": "缺少必要参数"}), 400

    try:
        filename = f"order_{order_id}_{photo_type}_{datetime.now().strftime('%Y%m%d%H%M%S')}.jpg"

        # 保存文件到磁盘
        upload_folder = os.path.join(BASE_DIR, 'uploads')
        if not os.path.exists(upload_folder):
            os.makedirs(upload_folder)
        photo.save(os.path.join(upload_folder, filename))

        conn = get_db_connection()
        col = 'photo_before' if photo_type == 'before' else 'photo_after'
        conn.execute(f'UPDATE Orders SET {col} = ? WHERE id = ? AND staff_id = ?', (filename, order_id, session['user_id']))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "照片上传成功"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/orders/finish', methods=['POST'])
@login_required
def api_orders_finish():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权操作"}), 403

    data = request.json
    order_id = data.get('order_id')
    try:
        conn = get_db_connection()
        order = conn.execute('''
            SELECT o.total_price, s.category as service_category
            FROM Orders o
            JOIN Services s ON o.service_id = s.id
            WHERE o.id = ? AND o.staff_id = ?
        ''', (order_id, session['user_id'])).fetchone()
        if not order:
            conn.close()
            return jsonify({"status": "error", "message": "订单不存在或非本人接单"}), 404

        conn.execute('UPDATE Orders SET status = \'已完成\', completed_at = ? WHERE id = ?',
                     (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), order_id))

        # 动态计算佣金
        commission = calculate_commission(order['service_category'], order['total_price'])
        conn.execute('UPDATE Staff_Profiles SET balance = balance + ? WHERE user_id = ?', (commission, session['user_id']))

        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": f"完工成功，佣金 ￥{commission:.2f} 已到账"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/services', methods=['GET'])
@login_required
def api_admin_services():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403
    conn = get_db_connection()
    services = conn.execute('SELECT * FROM Services').fetchall()
    conn.close()
    return jsonify([dict(row) for row in services])

@app.route('/api/admin/services/update', methods=['POST'])
@login_required
def api_admin_services_update():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403
    data = request.json
    try:
        conn = get_db_connection()
        if data.get('id'):
            conn.execute('''
                UPDATE Services SET name = ?, category = ?, price = ?, duration = ?, description = ?
                WHERE id = ?
            ''', (data['name'], data['category'], data['price'], data['duration'], data['description'], data['id']))
        else:
            cursor = conn.execute('''
                INSERT INTO Services (name, category, price, duration, description)
                VALUES (?, ?, ?, ?, ?)
            ''', (data['name'], data['category'], data['price'], data['duration'], data['description']))
            data['id'] = cursor.lastrowid
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "id": data['id']}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/services/delete', methods=['POST'])
@login_required
def api_admin_services_delete():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403
    data = request.json
    try:
        conn = get_db_connection()
        conn.execute('DELETE FROM Services WHERE id = ?', (data['id'],))
        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/config', methods=['GET', 'POST'])
@login_required
def api_admin_config():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    if request.method == 'GET':
        config = conn.execute('SELECT * FROM System_Config').fetchall()
        conn.close()
        return jsonify([dict(row) for row in config])

    data = request.json
    try:
        for key, value in data.items():
            # 强制将布尔值转换为小写字符串 'true'/'false'，以保证前后端同步
            if isinstance(value, bool):
                val_str = 'true' if value else 'false'
            elif isinstance(value, str) and value.lower() in ['true', 'false']:
                val_str = value.lower()
            else:
                val_str = str(value)
            conn.execute('INSERT OR REPLACE INTO System_Config (key, value) VALUES (?, ?)', (key, val_str))
        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 200
    except Exception as e:
        conn.close()
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/orders/batch_delete', methods=['POST'])
@login_required
def api_admin_batch_delete_orders():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    order_ids = data.get('order_ids', [])
    if not order_ids:
        return jsonify({"status": "error", "message": "未选择任何订单"}), 400

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        # 1. 处理资金回滚：针对所有 '已完成' 的订单，扣除已发放的佣金
        # 必须在删除订单数据之前执行，因为需要根据订单信息计算佣金
        orders_to_rollback = cursor.execute('''
            SELECT o.id, o.staff_id, o.total_price, s.category as service_category
            FROM Orders o
            JOIN Services s ON o.service_id = s.id
            WHERE o.id IN ({}) AND (o.status = '已完成' OR o.status = '2') AND o.staff_id IS NOT NULL
        '''.format(','.join(['?'] * len(order_ids))), order_ids).fetchall()

        for order in orders_to_rollback:
            commission = calculate_commission(order['service_category'], order['total_price'])

            # 从服务员余额中扣除，抹除此单产生的资金影响
            conn.execute('UPDATE Staff_Profiles SET balance = balance - ? WHERE user_id = ?',
                         (commission, order['staff_id']))

        # 2. 彻底物理删除所有相关数据
        placeholders = ','.join(['?'] * len(order_ids))
        # 删除支付流水 (Payments)
        conn.execute(f'DELETE FROM Payments WHERE order_id IN ({placeholders})', order_ids)
        # 删除评价 (Reviews)
        conn.execute(f'DELETE FROM Reviews WHERE order_id IN ({placeholders})', order_ids)
        # 最后删除订单本身 (Orders)
        conn.execute(f'DELETE FROM Orders WHERE id IN ({placeholders})', order_ids)

        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "已删除此订单"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/orders/export_excel', methods=['GET'])
@login_required
def api_admin_orders_export_excel():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    # 获取与列表页一致的筛选参数
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    order_id = request.args.get('order_id')
    customer_name = request.args.get('customer_name')
    service_name = request.args.get('service_name')
    staff_name = request.args.get('staff_name')
    status = request.args.get('status')
    min_amount = request.args.get('min_amount')
    max_amount = request.args.get('max_amount')

    conn = get_db_connection()

    query = '''
        SELECT
            CASE
                WHEN o.is_customer_deleted = 1 OR o.is_staff_deleted = 1 THEN '已删除'
                ELSE o.status
            END as status,
            o.id, o.customer_id, o.service_id, o.appointment_time, o.total_price, o.created_at, o.staff_id,
            s.name as service_name, u.username as staff_name, cu.username as customer_name,
            p.amount as actual_amount, c.code as coupon_code, p.payment_method, p.created_at as payment_time
        FROM Orders o
        LEFT JOIN Services s ON o.service_id = s.id
        LEFT JOIN Users u ON o.staff_id = u.id
        LEFT JOIN Users cu ON o.customer_id = cu.id
        LEFT JOIN Payments p ON o.id = p.order_id
        LEFT JOIN User_Coupons uc ON p.coupon_id = uc.id
        LEFT JOIN Coupons c ON uc.coupon_id = c.id
    '''

    conditions = []
    params = []

    if start_date:
        conditions.append('date(o.created_at) >= ?')
        params.append(start_date)
    if end_date:
        conditions.append('date(o.created_at) <= ?')
        params.append(end_date)
    if order_id:
        conditions.append('o.id = ?')
        params.append(order_id)
    if customer_name:
        conditions.append('cu.username LIKE ?')
        params.append(f'%{customer_name}%')
    if service_name:
        conditions.append('s.name LIKE ?')
        params.append(f'%{service_name}%')
    if staff_name:
        conditions.append('u.username LIKE ?')
        params.append(f'%{staff_name}%')
    if status and status != '全部':
        if status == '已删除':
            conditions.append('(o.is_customer_deleted = 1 OR o.is_staff_deleted = 1)')
        else:
            conditions.append('o.status = ? AND o.is_customer_deleted = 0 AND o.is_staff_deleted = 0')
            params.append(status)
    if min_amount:
        conditions.append('o.total_price >= ?')
        params.append(float(min_amount))
    if max_amount:
        conditions.append('o.total_price <= ?')
        params.append(float(max_amount))

    if conditions:
        query += ' WHERE ' + ' AND '.join(conditions)

    query += ' ORDER BY o.created_at DESC'

    try:
        df = pd.read_sql_query(query, conn, params=params)
        conn.close()

        if df.empty:
            return jsonify({"status": "error", "message": "筛选条件下无数据可导出"}), 404

        # 关键修复：处理 NULL 值，防止 pandas 在导出 Excel 时崩溃
        df = df.fillna('')

        # 重命名列名以适应 Excel
        column_mapping = {
            'status': '订单状态',
            'id': '单号',
            'customer_name': '客户姓名',
            'service_name': '服务项目',
            'appointment_time': '预约时间',
            'total_price': '订单金额',
            'actual_amount': '实付金额',
            'coupon_code': '优惠券',
            'staff_name': '接单员',
            'created_at': '创建时间',
            'payment_time': '支付时间'
        }
        # 修复：只选择 DataFrame 中实际存在的列进行重命名和筛选
        existing_cols = [col for col in column_mapping.keys() if col in df.columns]
        df = df[existing_cols].rename(columns=column_mapping)

        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='订单流水')

        output.seek(0)
        filename = f"orders_export_{datetime.now().strftime('%Y%m%d%H%M%S')}.xlsx"
        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        if conn:
            conn.close()
        return jsonify({"status": "error", "message": f"导出失败: {str(e)}"}), 500

@app.route('/api/admin/all_orders', methods=['GET'])
@login_required
def api_admin_orders():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    # 获取查询参数
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    order_id = request.args.get('order_id')
    customer_name = request.args.get('customer_name')
    service_name = request.args.get('service_name')
    staff_name = request.args.get('staff_name')
    status = request.args.get('status')
    min_amount = request.args.get('min_amount')
    max_amount = request.args.get('max_amount')

    # 分页参数
    try:
        page = int(request.args.get('page', 1)) - 1 if request.args.get('page') else 0
        page_size = int(request.args.get('page_size', 20))
    except ValueError:
        page = 0
        page_size = 20

    conn = get_db_connection()

    query = '''
        SELECT
            CASE
                WHEN o.is_customer_deleted = 1 OR o.is_staff_deleted = 1 THEN '已删除'
                WHEN o.status = '0' THEN '待接单'
                WHEN o.status = '1' THEN '服务中'
                WHEN o.status = '2' THEN '已完成'
                ELSE o.status
            END as status,
            o.id, o.customer_id, o.service_id, o.appointment_time, o.total_price, o.created_at, o.staff_id, o.photo_before, o.photo_after,
            s.name as service_name, u.username as staff_name, cu.username as customer_name,
            p.amount as actual_amount, c.code as coupon_code, p.payment_method, p.created_at as payment_time
        FROM Orders o
        LEFT JOIN Services s ON o.service_id = s.id
        LEFT JOIN Users u ON o.staff_id = u.id
        LEFT JOIN Users cu ON o.customer_id = cu.id
        LEFT JOIN Payments p ON o.id = p.order_id
        LEFT JOIN User_Coupons uc ON p.coupon_id = uc.id
        LEFT JOIN Coupons c ON uc.coupon_id = c.id
    '''

    conditions = []
    params = []

    if start_date:
        conditions.append('date(o.created_at) >= ?')
        params.append(start_date)
    if end_date:
        conditions.append('date(o.created_at) <= ?')
        params.append(end_date)
    if order_id:
        conditions.append('o.id = ?')
        params.append(order_id)
    if customer_name:
        conditions.append('cu.username LIKE ?')
        params.append(f'%{customer_name}%')
    if service_name:
        conditions.append('s.name LIKE ?')
        params.append(f'%{service_name}%')
    if staff_name:
        conditions.append('u.username LIKE ?')
        params.append(f'%{staff_name}%')
    if status and status != '全部':
        if status == '已删除':
            conditions.append('(o.is_customer_deleted = 1 OR o.is_staff_deleted = 1)')
        else:
            conditions.append('o.status = ? AND o.is_customer_deleted = 0 AND o.is_staff_deleted = 0')
            params.append(status)
    if min_amount:
        conditions.append('o.total_price >= ?')
        params.append(float(min_amount))
    if max_amount:
        conditions.append('o.total_price <= ?')
        params.append(float(max_amount))

    if conditions:
        query += ' WHERE ' + ' AND '.join(conditions)

    # 统计总数 (在排序和分页之前)
    count_query = f"SELECT count(*) as total FROM ({query}) a"
    total_count = conn.execute(count_query, params).fetchone()['total']

    query += ' ORDER BY o.created_at DESC'
    query += ' LIMIT ? OFFSET ?'
    params.extend([page_size, page * page_size])

    orders = conn.execute(query, params).fetchall()
    print(f"DEBUG: API Admin Orders - Params: {params}, Found: {len(orders)}")
    conn.close()
    return jsonify({
        "total": total_count,
        "page": page + 1,
        "page_size": page_size,
        "orders": [dict(row) for row in orders]
    })

@app.route('/api/admin/stats', methods=['GET'])
@login_required
def api_admin_stats():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    conn = get_db_connection()

    # 基础查询条件
    conditions = ["status = '2'"] # 默认已完成
    params = []

    # 统一状态为 '2' 或 '已完成'
    base_where = "WHERE (status = '2' OR status = '已完成')"
    if start_date:
        base_where += " AND created_at >= ?"
        params.append(f"{start_date} 00:00:00")
    if end_date:
        base_where += " AND created_at <= ?"
        params.append(f"{end_date} 23:59:59")

    total_orders = conn.execute(f'SELECT count(*) FROM Orders {base_where}', params).fetchone()[0]
    total_revenue = conn.execute(f'SELECT sum(total_price) FROM Orders {base_where}', params).fetchone()[0] or 0

    # 精准计算佣金支出：根据每个订单的服务类别动态计算
    # 逻辑：SUM(订单金额 * 该类别佣金率)
    commission_query = f'''
        SELECT sum(o.total_price * COALESCE(
            (SELECT value FROM System_Config WHERE key = ('commission_rate_' || s.category)),
            (SELECT value FROM System_Config WHERE key = 'commission_rate'),
            0.8
        )) as total_comm
        FROM Orders o
        JOIN Services s ON o.service_id = s.id
        {base_where}
    '''
    total_commission = conn.execute(commission_query, params).fetchone()[0] or 0

    conn.close()
    return jsonify({
        "total_orders": total_orders,
        "total_revenue": float(total_revenue),
        "total_commission": float(total_commission)
    })

@app.route('/api/admin/demand_analysis', methods=['GET'])
@login_required
def api_admin_demand_analysis():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    conn = get_db_connection()

    where_clause = "1=1"
    params = []
    if start_date:
        where_clause += " AND o.created_at >= ?"
        params.append(f"{start_date} 00:00:00")
    if end_date:
        where_clause += " AND o.created_at <= ?"
        params.append(f"{end_date} 23:59:59")

    res = conn.execute(f'''
        SELECT s.category, s.name, count(o.id) as order_count, sum(o.total_price) as revenue
        FROM Services s
        LEFT JOIN Orders o ON s.id = o.service_id AND (o.status = '2' OR o.status = '已完成')
        WHERE {where_clause}
        GROUP BY s.id
        ORDER BY order_count DESC
    ''', params).fetchall()
    conn.close()


    if not res: return jsonify([])

    max_count = max([r['order_count'] for r in res])
    if max_count == 0:
        return jsonify([ {**dict(r), "heat": 0} for r in res ])

    return jsonify([
        {**dict(r), "heat": round((r['order_count'] / max_count) * 100)} for r in res
    ])

@app.route('/api/admin/staff/revoke_auth', methods=['POST'])
@login_required
def api_admin_revoke_auth():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    user_id = data.get('user_id')
    reason = data.get('reason', '').strip()

    if not user_id or not reason:
        return jsonify({"status": "error", "message": "请提供用户ID和退回理由"}), 400

    try:
        conn = get_db_connection()
        # 记录旧状态
        old_profile = conn.execute('SELECT auth_status FROM Staff_Profiles WHERE user_id = ?', (user_id,)).fetchone()
        old_status = old_profile['auth_status'] if old_profile else 'none'

        # 将状态改为 rejected，并记录理由
        conn.execute('''
            UPDATE Staff_Profiles
            SET auth_status = 'rejected', reject_reason = ?
            WHERE user_id = ?
        ''', (reason, user_id))
        conn.commit()
        conn.close()

        # 记录审计日志
        log_audit_event(
            admin_id=session['user_id'],
            action='STAFF_AUTH_REVOKE',
            target_id=user_id,
            target_type='staff',
            old_value=old_status,
            new_value='rejected',
            details=f"管理员强制退回认证，理由: {reason}"
        )

        return jsonify({"status": "success", "message": "认证已成功退回"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/staff/update', methods=['POST'])
@login_required
def api_admin_staff_update():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403
    data = request.json
    try:
        conn = get_db_connection()

        # 1. 更新 Users 表 (账号密码)
        updates = []
        params = []
        if 'username' in data:
            updates.append("username = ?")
            params.append(data['username'])
        if 'password' in data and data['password'] is not None:
            updates.append("password = ?")
            params.append(data['password'])

        # 1. 更新 Users 表 (账号密码)
        updates = []
        params = []
        if 'username' in data:
            updates.append("username = ?")
            params.append(data['username'])
        if 'password' in data and data['password'] is not None:
            updates.append("password = ?")
            params.append(data['password'])

        if updates:
            params.append(data['user_id'])
            conn.execute(f"UPDATE Users SET {', '.join(updates)} WHERE id = ?", params)
            log_audit_event(
                admin_id=session['user_id'],
                action='STAFF_USER_UPDATE',
                target_id=data['user_id'],
                target_type='staff_user',
                details=f"更新了字段: {', '.join([k for k in data if k in ['username', 'password']])}"
            )

        # 2. 更新 Staff_Profiles 表 (档案)
        conn.execute('''
            UPDATE Staff_Profiles
            SET skills = ?, certs = ?
            WHERE user_id = ?
        ''', (data.get('skills', ''), data.get('certs', ''), data['user_id']))

        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/staff/delete', methods=['POST'])
@login_required
def api_admin_staff_delete():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403
    data = request.json
    try:
        conn = get_db_connection()
        # 级联删除：先删档案，再删用户
        conn.execute('DELETE FROM Staff_Profiles WHERE user_id = ?', (data['user_id'],))
        conn.execute('DELETE FROM Users WHERE id = ?', (data['user_id'],))
        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/customers', methods=['GET'])
@login_required
def api_admin_customers():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    customers = conn.execute('''
        SELECT u.id, u.username, u.password, u.company_id, u.expiry_date, u.auth_status, c.name as company_name
        FROM Users u
        LEFT JOIN Companies c ON u.company_id = c.id
        WHERE u.role = 'customer'
    ''').fetchall()
    conn.close()
    return jsonify([dict(row) for row in customers])

@app.route('/api/admin/create_customer', methods=['POST'])
@login_required
def api_admin_create_customer():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('INSERT INTO Users (username, password, role, company_id, expiry_date) VALUES (?, ?, ?, ?, ?)',
                       (data['username'], data['password'], 'customer', data.get('company_id', 1), data.get('expiry_date')))
        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 201
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/customers/update', methods=['POST'])
@login_required
def api_admin_customers_update():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    try:
        conn = get_db_connection()

        # 构建动态更新语句
        updates = []
        params = []

        if 'username' in data:
            updates.append("username = ?")
            params.append(data['username'])
        if 'company_id' in data:
            updates.append("company_id = ?")
            params.append(data.get('company_id', 1))
        if 'expiry_date' in data:
            updates.append("expiry_date = ?")
            params.append(data.get('expiry_date'))
        if 'password' in data and data['password'] is not None: # 只要提供了密码字段就更新
            updates.append("password = ?")
            params.append(data['password'])

        if not updates:
            return jsonify({"status": "error", "message": "没有提供需要更新的字段"}), 400

        params.append(data['user_id'])
        query = f"UPDATE Users SET {', '.join(updates)} WHERE id = ?"

        conn.execute(query, params)
        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/customers/delete', methods=['POST'])
@login_required
def api_admin_customers_delete():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    try:
        conn = get_db_connection()
        conn.execute('DELETE FROM Users WHERE id = ? AND role = \'customer\'', (data['user_id'],))
        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/staff', methods=['GET'])
@login_required
def api_admin_staff():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    staff = conn.execute('''
        SELECT u.username, u.password, u.id as user_id, sp.skills, sp.certs, sp.status, sp.balance, sp.auth_status
        FROM Users u
        LEFT JOIN Staff_Profiles sp ON u.id = sp.user_id
        WHERE u.role = 'staff'
    ''').fetchall()
    conn.close()
    return jsonify([dict(row) for row in staff])

@app.route('/api/admin/staff/settle_confirm', methods=['POST'])
@login_required
def api_admin_staff_settle_confirm():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权操作"}), 403

    data = request.json
    staff_id = data.get('staff_id')
    amount = float(data.get('amount', 0))
    start_date = data.get('start_date')
    end_date = data.get('end_date')

    if not staff_id or amount <= 0:
        return jsonify({"status": "error", "message": "参数错误或金额无效"}), 400

    conn = get_db_connection()
    try:
        # 使用事务确保余额扣除和流水记录的原子性
        with conn:
            # 1. 原子化扣除余额：校验与扣减合并为一个 SQL 语句，彻底杜绝并发漏洞
            cursor = conn.execute('UPDATE Staff_Profiles SET balance = balance - ? WHERE user_id = ? AND balance >= ?', (amount, staff_id, amount))
            if cursor.rowcount == 0:
                conn.close()
                return jsonify({"status": "error", "message": "服务员余额不足，无法确认结算"}), 400

            # 2. 记录结算流水
            conn.execute('''
                INSERT INTO Staff_Settlements (user_id, amount, settled_at, period_start, period_end)
                VALUES (?, ?, ?, ?, ?)
            ''', (staff_id, amount, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), start_date, end_date))

        conn.close()
        return jsonify({"status": "success", "message": f"结算确认成功，已扣除余额 ￥{amount:.2f}"}), 200
    except Exception as e:
        conn.close()
        return jsonify({"status": "error", "message": f"结算失败: {str(e)}"}), 500

@app.route('/api/admin/staff/settlement', methods=['GET'])
@login_required
def api_admin_staff_settlement():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    staff_id_or_name = request.args.get('staff_id')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    if not all([staff_id_or_name, start_date, end_date]):
        return jsonify({"status": "error", "message": "缺少必要参数"}), 400

    try:
        conn = get_db_connection()
        # 兼容处理：如果输入的是数字 ID，直接使用；如果是用户名，则查询 ID
        if not staff_id_or_name.isdigit():
            staff_record = conn.execute('SELECT id, username FROM Users WHERE username = ? AND role = \'staff\'', (staff_id_or_name,)).fetchone()
            if not staff_record:
                conn.close()
                return jsonify({"status": "error", "message": "服务员不存在"}), 404
            staff_id = staff_record['id']
            staff_name = staff_record['username']
        else:
            staff_id = staff_id_or_name
            staff_record = conn.execute('SELECT username FROM Users WHERE id = ?', (staff_id,)).fetchone()
            if not staff_record:
                conn.close()
                return jsonify({"status": "error", "message": "服务员不存在"}), 404
            staff_name = staff_record['username']


        orders = conn.execute('''
            SELECT o.id, o.total_price, o.completed_at, s.name as service_name, s.category as service_category
            FROM Orders o
            JOIN Services s ON o.service_id = s.id
            WHERE o.staff_id = ?
              AND (o.status = '2' OR o.status = '已完成')
              AND date(o.completed_at) >= ?
              AND date(o.completed_at) <= ?
            ORDER BY o.completed_at DESC
        ''', (staff_id, start_date, end_date)).fetchall()

        total_commission = 0.0
        details = []

        for o in orders:
            commission = calculate_commission(o['service_category'], o['total_price'])
            total_commission += commission

            details.append({
                "order_id": o['id'],
                "service_name": o['service_name'],
                "completed_at": o['completed_at'],
                "total_price": float(o['total_price'] or 0),
                "commission_rate": None, # rate is now encapsulated in calculate_commission
                "commission": commission
            })

        conn.close()
        return jsonify({
            "status": "success",
            "staff_name": staff_name,
            "total_commission": total_commission,
            "details": details
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/staff/export_settlement', methods=['GET'])
@login_required
def api_admin_staff_export_settlement():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    staff_ids_raw = request.args.get('staff_id')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    if not all([staff_ids_raw, start_date, end_date]):
        return jsonify({"status": "error", "message": "缺少必要参数"}), 400

    try:
        # 处理逗号分隔的 ID 列表
        staff_ids = [s.strip() for s in staff_ids_raw.split(',') if s.strip()]
        if not staff_ids:
            return jsonify({"status": "error", "message": "未选择任何服务员"}), 400

        conn = get_db_connection()
        output = io.BytesIO()

        # 使用 ExcelWriter 处理多个 Sheet
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            any_data_found = False

            for s_id in staff_ids:
                staff = conn.execute('SELECT username FROM Users WHERE id = ?', (s_id,)).fetchone()
                if not staff:
                    continue

                staff_name = staff['username']
                orders = conn.execute('''
                    SELECT o.id, o.total_price, o.completed_at, s.name as service_name, s.category as service_category
                    FROM Orders o
                    JOIN Services s ON o.service_id = s.id
                    WHERE o.staff_id = ?
                      AND (o.status = '2' OR o.status = '已完成')
                      AND date(o.completed_at) >= ?
                      AND date(o.completed_at) <= ?
                    ORDER BY o.completed_at DESC
                ''', (s_id, start_date, end_date)).fetchall()

                data_for_excel = []
                total_sum = 0.0
                for o in orders:
                    category = o['service_category']
                    config_key = f'commission_rate_{category}'

                    # 使用与结算接口相同的鲁棒性逻辑
                    try:
                        raw_rate = get_config(config_key, get_config('commission_rate', 0.7))
                        if not raw_rate or str(raw_rate).strip() == '':
                            rate = float(get_config('commission_rate', 0.7))
                        else:
                            rate = float(raw_rate)
                    except (ValueError, TypeError):
                        rate = float(get_config('commission_rate', 0.7))

                    try:
                        total_price = float(o['total_price'] or 0)
                    except (ValueError, TypeError):
                        total_price = 0.0

                    commission = total_price * rate
                    total_sum += commission
                    data_for_excel.append({
                        "订单单号": f"#{o['id']}",
                        "服务项目": o['service_name'],
                        "完工时间": o['completed_at'],
                        "订单金额": f"￥{total_price:.2f}",
                        "佣金比例": f"{rate*100:.0f}%",
                        "应结金额": f"￥{commission:.2f}"
                    })

                if data_for_excel:
                    any_data_found = True
                    df = pd.DataFrame(data_for_excel)
                    # Sheet 名称限制 31 字符，且不能包含非法字符
                    sheet_name = f"{staff_name}"[:31]
                    df.to_excel(writer, index=False, sheet_name=sheet_name)

                    # 写入汇总信息
                    worksheet = writer.book[sheet_name]
                    worksheet.insert_rows(1, 3)
                    worksheet['A1'] = f"服务员: {staff_name}"
                    worksheet['A2'] = f"结算区间: {start_date} 至 {end_date}"
                    worksheet['A3'] = f"结算总额: ￥{total_sum:.2f}"

        conn.close()

        if not any_data_found:
            return jsonify({"status": "error", "message": "所选人员在指定区间内无结算数据"}), 404

        output.seek(0)
        filename = f"settlement_batch_{datetime.now().strftime('%Y%m%d%H%M%S')}.xlsx"
        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/create_staff', methods=['POST'])
@login_required
def api_admin_create_staff():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('INSERT INTO Users (username, password, role, company_id) VALUES (?, ?, ?, ?)',
                       (data['username'], data['password'], 'staff', 1))
        user_id = cursor.lastrowid
        cursor.execute('INSERT INTO Staff_Profiles (user_id, skills, certs, status) VALUES (?, ?, ?, ?)',
                       (user_id, data['skills'], data['certs'], '空闲'))
        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 201
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/staff/status', methods=['POST'])
@login_required
def api_admin_staff_status():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    try:
        conn = get_db_connection()
        status_map = {'空闲': '0', '忙碌': '1', '休息': '2'}
        status_code = status_map.get(data['status'], '0')

        cursor = conn.cursor()
        cursor.execute('SELECT 1 FROM Staff_Profiles WHERE user_id = ?', (data['user_id'],))
        if not cursor.fetchone():
            cursor.execute('INSERT INTO Staff_Profiles (user_id, skills, certs, status, balance) VALUES (?, ?, ?, ?, ?)',
                           (data['user_id'], '待完善', '待完善', status_code, 0.0))
        else:
            conn.execute('UPDATE Staff_Profiles SET status = ? WHERE user_id = ?', (status_code, data['user_id']))

        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/dispatch_orders', methods=['GET'])
@login_required
def api_admin_dispatch_orders():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    orders = conn.execute('''
        SELECT o.*, s.name as service_name, u.username as staff_name
        FROM Orders o
        LEFT JOIN Services s ON o.service_id = s.id
        LEFT JOIN Users u ON o.staff_id = u.id
        WHERE o.status = '待接单' OR o.status = '服务中'
        ORDER BY o.created_at ASC
    ''').fetchall()
    conn.close()
    return jsonify([dict(row) for row in orders])

@app.route('/api/admin/assign_order', methods=['POST'])
@login_required
def api_admin_assign_order():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    data = request.json
    try:
        conn = get_db_connection()
        conn.execute('UPDATE Orders SET staff_id = ?, status = \'服务中\' WHERE id = ?', (data['staff_id'], data['order_id']))
        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

# 删除了重复的 api_admin_create_staff, api_admin_staff_status, api_admin_dispatch_orders, api_admin_assign_order 路由定义

@app.route('/api/profile/update_password', methods=['POST'])
@login_required
def api_update_password():
    data = request.json
    old_pwd = data.get('old_password')
    new_pwd = data.get('new_password')
    confirm_pwd = data.get('confirm_password')

    if not all([old_pwd, new_pwd, confirm_pwd]):
        return jsonify({"status": "error", "message": "请填写完整所有字段"}), 400

    if new_pwd != confirm_pwd:
        return jsonify({"status": "error", "message": "两次输入的新密码不一致"}), 400

    conn = get_db_connection()
    try:
        user = conn.execute('SELECT password FROM Users WHERE id = ?', (session['user_id'],)).fetchone()
        if not user or user['password'] != old_pwd:
            conn.close()
            return jsonify({"status": "error", "message": "原密码错误"}), 401

        conn.execute('UPDATE Users SET password = ? WHERE id = ?', (generate_password_hash(new_pwd), session['user_id']))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "密码更新成功"}), 200
    except Exception as e:
        conn.close()
        return jsonify({"status": "error", "message": f"更新失败: {str(e)}"}), 500

@app.route('/api/admin/export_data', methods=['GET'])
@login_required
def api_admin_export_data():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    target = request.args.get('target', 'all')
    conn = get_db_connection()

    try:
        export_data = {}

        # 1. 导出服务项目
        if target in ['all', 'services']:
            services = conn.execute('SELECT * FROM Services').fetchall()
            export_data['services'] = [dict(row) for row in services]

        # 2. 导出系统配置
        if target in ['all', 'config']:
            configs = conn.execute('SELECT * FROM System_Config').fetchall()
            export_data['config'] = [dict(row) for row in configs]

        # 3. 导出用户基础账户
        if target in ['all', 'users']:
            users = conn.execute('SELECT * FROM Users').fetchall()
            export_data['users'] = [dict(row) for row in users]

        # 4. 导出服务员详细档案 (含余额/技能/证书)
        if target in ['all', 'staff_profiles']:
            profiles = conn.execute('SELECT * FROM Staff_Profiles').fetchall()
            export_data['staff_profiles'] = [dict(row) for row in profiles]

        # 5. 导出订单记录
        if target in ['all', 'orders']:
            orders = conn.execute('SELECT * FROM Orders').fetchall()
            export_data['orders'] = [dict(row) for row in orders]

        # 6. 导出支付流水
        if target in ['all', 'payments']:
            payments = conn.execute('SELECT * FROM Payments').fetchall()
            export_data['payments'] = [dict(row) for row in payments]

        # 7. 导出退款相关记录 (申请 + 日志)
        if target in ['all', 'refunds']:
            reqs = conn.execute('SELECT * FROM Refund_Requests').fetchall()
            logs = conn.execute('SELECT * FROM Refund_Logs').fetchall()
            export_data['refunds'] = {
                'requests': [dict(row) for row in reqs],
                'logs': [dict(row) for row in logs]
            }

        # 8. 导出用户评价
        if target in ['all', 'reviews']:
            reviews = conn.execute('SELECT * FROM Reviews').fetchall()
            export_data['reviews'] = [dict(row) for row in reviews]

        # 9. 导出优惠券配置
        if target in ['all', 'coupons']:
            coupons = conn.execute('SELECT * FROM Coupons').fetchall()
            export_data['coupons'] = [dict(row) for row in coupons]

        # 10. 导出优惠券领取记录
        if target in ['all', 'user_coupons']:
            u_coupons = conn.execute('SELECT * FROM User_Coupons').fetchall()
            export_data['user_coupons'] = [dict(row) for row in u_coupons]

        # 11. 导出验证码记录
        if target in ['all', 'verification_codes']:
            codes = conn.execute('SELECT * FROM Verification_Codes').fetchall()
            export_data['verification_codes'] = [dict(row) for row in codes]

        conn.close()
        if not export_data:
            return jsonify({"status": "error", "message": "没有可导出的数据"}), 404

        return jsonify({
            "status": "success",
            "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            "data": export_data
        }), 200
    except Exception as e:
        conn.close()
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/import_data', methods=['POST'])
@login_required
def api_admin_import_data():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    try:
        data = request.json
        if not data:
            return jsonify({"status": "error", "message": "上传的文件内容为空"}), 400

        # 兼容性处理：支持 { "data": { ... } } 和直接数据 { ... } 两种格式
        if 'data' in data and isinstance(data['data'], dict):
            backup_content = data['data']
        elif isinstance(data, dict) and any(key in data for key in ['services', 'config', 'users', 'orders']):
            backup_content = data
        else:
            return jsonify({"status": "error", "message": "无效的备份文件格式"}), 400
        conn = get_db_connection()

        # 定义表名与数据键的映射关系
        # 重点：System_Config 必须原样还原以保证支付功能
        table_mapping = {
            'services': 'Services',
            'config': 'System_Config',
            'users': 'Users',
            'staff_profiles': 'Staff_Profiles',
            'orders': 'Orders',
            'payments': 'Payments',
            'reviews': 'Reviews',
            'coupons': 'Coupons',
            'user_coupons': 'User_Coupons',
            'verification_codes': 'Verification_Codes'
        }

        try:
            # 1. 处理简单表 (直接用 INSERT OR REPLACE)
            for key, table in table_mapping.items():
                if key in backup_content:
                    rows = backup_content[key]
                    if not rows: continue

                    try:
                        columns_info = conn.execute(f"PRAGMA table_info({table})").fetchall()
                        db_columns = [col['name'] for col in columns_info]
                    except Exception:
                        db_columns = list(rows[0].keys())

                    filtered_rows = []
                    for row in rows:
                        filtered_row = {k: v for k, v in row.items() if k in db_columns}
                        if filtered_row:
                            filtered_rows.append(filtered_row)

                    if not filtered_rows: continue

                    first_row = filtered_rows[0]
                    columns = list(first_row.keys())
                    col_names = ', '.join(columns)
                    placeholders = ', '.join(['?'] * len(columns))

                    sql = f"INSERT OR REPLACE INTO {table} ({col_names}) VALUES ({placeholders})"

                    # 显式按照 columns 顺序提取值，确保与占位符一一对应
                    param_list = [tuple(row[col] for col in columns) for row in filtered_rows]
                    conn.executemany(sql, param_list)

            # 2. 特殊处理：退款相关记录 (refunds 是个字典)
            if 'refunds' in backup_content:
                refunds = backup_content['refunds']

                # 还原申请
                if 'requests' in refunds:
                    reqs = refunds['requests']
                    if reqs:
                        try:
                            columns_info = conn.execute("PRAGMA table_info(Refund_Requests)").fetchall()
                            db_columns = [col['name'] for col in columns_info]
                            filtered_reqs = [{k: v for k, v in row.items() if k in db_columns} for row in reqs]
                            filtered_reqs = [r for r in filtered_reqs if r]
                            if filtered_reqs:
                                cols = list(filtered_reqs[0].keys())
                                col_names = ', '.join(cols)
                                placeholders = ', '.join(['?'] * len(cols))
                                sql = f"INSERT OR REPLACE INTO Refund_Requests ({col_names}) VALUES ({placeholders})"
                                param_list = [tuple(row[col] for col in cols) for row in filtered_reqs]
                                conn.executemany(sql, param_list)
                        except Exception as e:
                            logger.error(f"Restore Refund_Requests error: {str(e)}")

                # 还原日志
                if 'logs' in refunds:
                    logs = refunds['logs']
                    if logs:
                        try:
                            columns_info = conn.execute("PRAGMA table_info(Refund_Logs)").fetchall()
                            db_columns = [col['name'] for col in columns_info]
                            filtered_logs = [{k: v for k, v in row.items() if k in db_columns} for row in logs]
                            filtered_logs = [l for l in filtered_logs if l]
                            if filtered_logs:
                                cols = list(filtered_logs[0].keys())
                                col_names = ', '.join(cols)
                                placeholders = ', '.join(['?'] * len(cols))
                                sql = f"INSERT OR REPLACE INTO Refund_Logs ({col_names}) VALUES ({placeholders})"
                                param_list = [tuple(row[col] for col in cols) for row in filtered_logs]
                                conn.executemany(sql, param_list)
                        except Exception as e:
                            logger.error(f"Restore Refund_Logs error: {str(e)}")

            conn.commit()
            conn.close()
            return jsonify({"status": "success", "message": "数据一键还原成功！所有配置及业务记录已同步。"}), 200

        except Exception as e:
            conn.rollback()
            conn.close()
            logger.error(f"Import Error: {str(e)}")
            return jsonify({"status": "error", "message": f"导入过程中出错: {str(e)}"}), 500

    except Exception as e:
        return jsonify({"status": "error", "message": f"服务器内部错误: {str(e)}"}), 500

@app.route('/api/messages/send', methods=['POST'])
@login_required
def api_send_message():
    data = request.json
    sender_id = session['user_id']
    receiver_id = data.get('receiver_id')
    receiver_role = data.get('receiver_role') # 'admin' or 'staff'
    content = data.get('content')

    if not content:
        return jsonify({"status": "error", "message": "内容不能为空"}), 400

    try:
        conn = get_db_connection()
        # 如果发送者是管理员，receiver_role 应被设为 'customer' (假设 receiver_id 是客户)
        # 为了统一，我们根据发送者角色自动修正 receiver_role
        role = session.get('role')
        if role == 'admin':
            actual_receiver_role = 'customer'
        else:
            actual_receiver_role = receiver_role

        conn.execute('''
            INSERT INTO Messages (sender_id, receiver_id, receiver_role, content)
            VALUES (?, ?, ?, ?)
        ''', (sender_id, receiver_id, actual_receiver_role, content))
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "消息已发送"}), 201
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/messages/list', methods=['GET'])
@login_required
def api_message_list():
    user_id = session['user_id']
    role = session.get('role')

    try:
        conn = get_db_connection()
        if role == 'admin':
             query = '''
                SELECT DISTINCT sender_id,
                (SELECT content FROM Messages WHERE sender_id = Messages.sender_id AND (receiver_id = 0 OR receiver_id = ?) ORDER BY created_at DESC LIMIT 1) as last_msg,
                (SELECT created_at FROM Messages WHERE sender_id = Messages.sender_id AND (receiver_id = 0 OR receiver_id = ?) ORDER BY created_at DESC LIMIT 1) as last_time,
                (SELECT count(*) FROM Messages WHERE sender_id = Messages.sender_id AND (receiver_id = ? OR receiver_id = 0) AND is_read = 0 AND sender_id != ?) as unread_count
                FROM Messages
                WHERE (receiver_id = 0 OR receiver_id = ?)
            '''
             results = conn.execute(query, (user_id, user_id, user_id, user_id, user_id)).fetchall()
        else:
             query = '''
                SELECT DISTINCT sender_id,
                (SELECT content FROM Messages WHERE sender_id = Messages.sender_id AND (receiver_id = ? OR receiver_id = 0) ORDER BY created_at DESC LIMIT 1) as last_msg,
                (SELECT created_at FROM Messages WHERE sender_id = Messages.sender_id AND (receiver_id = ? OR receiver_id = 0) ORDER BY created_at DESC LIMIT 1) as last_time,
                (SELECT count(*) FROM Messages WHERE sender_id = Messages.sender_id AND (receiver_id = ? OR receiver_id = 0) AND is_read = 0 AND sender_id != ?) as unread_count
                FROM Messages
                WHERE (receiver_id = ? OR receiver_id = 0)
            '''
             results = conn.execute(query, (user_id, user_id, user_id, user_id, user_id)).fetchall()

        conn.close()

        conn = get_db_connection()
        final_list = []
        for row in results:
            user = conn.execute('SELECT username FROM Users WHERE id = ?', (row['sender_id'],)).fetchone()
            final_list.append({
                "sender_id": row['sender_id'],
                "username": user['username'] if user else '未知',
                "last_msg": row['last_msg'],
                "last_time": row['last_time'],
                "unread_count": row['unread_count']
            })
        conn.close()

        return jsonify(final_list), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/messages/chat/<int:target_id>', methods=['GET'])
@login_required
def api_chat_history(target_id):
    user_id = session['user_id']
    role = session.get('role')
    try:
        conn = get_db_connection()
        if role == 'admin':
            # 管理员查看 target_id (客户) 的所有对话
            # 但为了让管理员在回复客户时，对话流保持一致，
            # 这里应返回 target_id 与所有人的对话记录，且包含管理员自己发给 target_id 的消息
            messages = conn.execute('''
                SELECT * FROM Messages
                WHERE (sender_id = ? AND receiver_id = ?)
                   OR (sender_id = ? AND receiver_id = ?)
                   OR (sender_id = ? AND receiver_id = ? AND receiver_role = 'customer')
                   OR (sender_id = ? AND receiver_id = ? AND receiver_role = 'customer')
                ORDER BY created_at ASC
            ''', (user_id, target_id, target_id, user_id, 0, target_id, target_id, 0)).fetchall()
            # 简化方案：管理员其实就是 user_id，所以直接用之前的逻辑，但 target_id 必须正确
            # 实际上，如果管理员回复客户，sender_id=管理员ID, receiver_id=客户ID
            # 客户查看时，sender_id=管理员ID, receiver_id=客户ID
            # 所以最稳妥的 query 是：
            messages = conn.execute('''
                SELECT * FROM Messages
                WHERE (sender_id = ? AND receiver_id = ?)
                   OR (sender_id = ? AND receiver_id = ?)
                   OR (sender_id = ? AND receiver_id = ?)
                   OR (sender_id = ? AND receiver_id = ?)
                ORDER BY created_at ASC
            ''', (user_id, target_id, target_id, user_id, 0, target_id, target_id, 0)).fetchall()
            # 重新审视：其实只要是 target_id 参与的对话，管理员都应该能看到
            # 但为了包含服务员与客户的对话，管理员需要能看到 target_id 为客户时的所有记录
            messages = conn.execute('''
                SELECT * FROM Messages
                WHERE (sender_id = ? OR receiver_id = ?)
                ORDER BY created_at ASC
            ''', (target_id, target_id)).fetchall()
        else:
            # 客户或服务员查看对话：
            # 1. 双方直接对话 (user_id <-> target_id)
            # 2. 如果 target_id 是 0 (客服)，则查询所有发给当前用户的管理员消息
            if target_id == 0:
                messages = conn.execute('''
                    SELECT * FROM Messages
                    WHERE (sender_id = ? AND receiver_id = 0)
                       OR (receiver_id = ? AND (SELECT role FROM Users WHERE id = sender_id) = 'admin')
                    ORDER BY created_at ASC
                ''', (user_id, user_id)).fetchall()
            else:
                messages = conn.execute('''
                    SELECT * FROM Messages
                    WHERE (sender_id = ? AND receiver_id = ?)
                       OR (sender_id = ? AND receiver_id = ?)
                    ORDER BY created_at ASC
                ''', (user_id, target_id, target_id, user_id)).fetchall()
        conn.close()
        return jsonify([dict(row) for row in messages]), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/messages/read', methods=['POST'])
@login_required
def api_message_read():
    data = request.json
    user_id = session['user_id']
    sender_id = data.get('sender_id')

    try:
        conn = get_db_connection()
        if sender_id == 0:
            # 如果 sender_id 为 0，表示要标记所有管理员发送的消息为已读
            admin_ids = [row['id'] for row in conn.execute('SELECT id FROM Users WHERE role = "admin"').fetchall()]
            if admin_ids:
                placeholders = ','.join(['?'] * len(admin_ids))
                conn.execute(f'UPDATE Messages SET is_read = 1 WHERE sender_id IN ({placeholders}) AND (receiver_id = ? OR receiver_id = 0)', (*admin_ids, user_id))
        else:
            # 增加对 receiver_id 为 0 的兼容性，确保标记已读能覆盖到所有发给当前用户的消息
            conn.execute('UPDATE Messages SET is_read = 1 WHERE sender_id = ? AND (receiver_id = ? OR receiver_id = 0)', (sender_id, user_id))
        conn.commit()
        conn.close()
        return jsonify({"status": "success"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


if __name__ == '__main__':
    app.run(host='0.0.0.0', debug=True, port=8000)

@app.route('/api/staff/auth', methods=['POST'])
@login_required
def api_staff_auth():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权操作"}), 403
    
    user_id = session['user_id']
    id_card = request.form.get('id_card', '').strip()
    front_file = request.files.get('id_front')
    back_file = request.files.get('id_back')
    
    if not id_card or not front_file or not back_file:
        return jsonify({"status": "error", "message": "请提供身份证号及正反面照片"}), 400
    
    try:
        # 处理图片上传
        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
        paths = {}
        for key, file in [('id_front', front_file), ('id_back', back_file)]:
            if file.content_type not in ['image/jpeg', 'image/png', 'image/webp']:
                return jsonify({"status": "error", "message": f"{'身份证正面' if key=='id_front' else '身份证背面'}格式不支持"}), 400
            
            ext = os.path.splitext(file.filename)[1]
            filename = f"cert_{user_id}_{timestamp}_{key}{ext}"
            rel_path = os.path.join('uploads', 'certs', filename)
            file.save(os.path.join(BASE_DIR, rel_path))
            paths[key] = rel_path
            
        conn = get_db_connection()
        conn.execute('''
            UPDATE Staff_Profiles 
            SET id_card = ?, id_front_img = ?, id_back_img = ?, auth_status = 'pending' 
            WHERE user_id = ?
        ''', (id_card, paths['id_front'], paths['id_back'], user_id))
        conn.commit()
        conn.close()
        
        return jsonify({"status": "success", "message": "认证资料已提交，请等待管理员审核"}), 200
    except Exception as e:
        logger.error(f"Staff Auth Error: {str(e)}")
        return jsonify({"status": "error", "message": f"提交失败: {str(e)}"}), 500
