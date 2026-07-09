from flask import Flask, request, jsonify, send_from_directory, send_file, session, redirect, url_for
import sqlite3
import os
import pandas as pd
import io
import uuid
from datetime import datetime
from functools import wraps

app = Flask(__name__)
app.secret_key = 'yh_housekeeping_secret_key_2026'

# 使用相对路径
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'db', 'yh_jxc_easyH5.db')

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({"status": "error", "message": "请先登录"}), 401
        return f(*args, **kwargs)
    return decorated_function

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

    if 'user_id' not in session:
        return redirect(url_for('serve_static', path='login.html'))

    # 角色权限映射表
    ROLE_PERMISSIONS = {
        'admin': ['admin.html', 'summary.html', 'profile.html', 'login.html'],
        'staff': ['staff_tasks.html', 'order_execute.html', 'profile.html', 'login.html', 'order_detail.html'],
        'customer': ['customer_home.html', 'customer_summary.html', 'order_detail.html', 'profile.html', 'payment.html', 'login.html']
    }

    user_role = session.get('role')
    allowed_pages = ROLE_PERMISSIONS.get(user_role, [])

    if path not in allowed_pages:
        # 如果访问非法页面，根据角色重定向回各自的首页
        if user_role == 'admin':
            return redirect(url_for('serve_static', path='admin.html'))
        elif user_role == 'staff':
            return redirect(url_for('serve_static', path='staff_tasks.html'))
        else:
            return redirect(url_for('serve_static', path='customer_home.html'))

    return send_from_directory(BASE_DIR, path)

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
    return redirect(url_for('index'))

# --- 全局配置助手 ---

def get_config(key, default=None):
    conn = get_db_connection()
    row = conn.execute('SELECT value FROM System_Config WHERE key = ?', (key,)).fetchone()
    conn.close()
    return row['value'] if row else default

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
            WHERE customer_id = ? AND status = '已完成' AND is_customer_deleted = 0
        '''
        params = [user_id]

        if start_date:
            query += ' AND date(created_at) >= ?'
            params.append(start_date)
        if end_date:
            query += ' AND date(created_at) <= ?'
            params.append(end_date)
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

# --- 用户端 API ---

@app.route('/api/services', methods=['GET'])
@login_required
def api_services():
    conn = get_db_connection()
    services = conn.execute('SELECT * FROM Services').fetchall()
    conn.close()
    return jsonify([dict(row) for row in services])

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
            INSERT INTO Orders (customer_id, service_id, appointment_time, total_price, status, created_at)
            VALUES (?, ?, ?, ?, '待支付', ?)
        ''', (session['user_id'], data['service_id'], data['time'], data['price'], datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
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
    """模拟支付回调接口"""
    data = request.json
    transaction_id = data.get('transaction_id')

    conn = get_db_connection()
    payment = conn.execute('SELECT * FROM Payments WHERE transaction_id = ?', (transaction_id,)).fetchone()

    if not payment:
        conn.close()
        return jsonify({"status": "error", "message": "支付流水不存在"}), 404

    try:
        # 1. 更新支付状态
        conn.execute('UPDATE Payments SET status = \'completed\', updated_at = ? WHERE transaction_id = ?',
                     (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), transaction_id))

        # 2. 更新订单状态为 '待接单' (支付完成后才允许服务员抢单)
        conn.execute('UPDATE Orders SET status = \'待接单\' WHERE id = ?', (payment['order_id'],))

        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "支付成功，订单已进入排队队列"}), 200
    except Exception as e:
        conn.close()
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/my_orders', methods=['GET'])
@login_required
def api_my_orders():
    conn = get_db_connection()
    role = session.get('role')
    user_id = session['user_id']

    if role == 'customer':
        orders = conn.execute('''
            SELECT o.*, s.name as service_name, u.username as staff_name
            FROM Orders o
            JOIN Services s ON o.service_id = s.id
            LEFT JOIN Users u ON o.staff_id = u.id AND u.role = 'staff'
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
        return jsonify({"status": "success", "message": "订单已成功隐藏"}), 200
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
        WHERE staff_id = ? AND status = '已完成' AND date(completed_at) = date('now')
    ''', (user_id,)).fetchone()[0]

    # 2. 查询余额
    profile = conn.execute('SELECT balance FROM Staff_Profiles WHERE user_id = ?', (user_id,)).fetchone()
    balance = profile['balance'] if profile else 0.0

    conn.close()
    return jsonify({
        "done_count": done_count,
        "balance": balance
    })

@app.route('/api/staff/tasks', methods=['GET'])
@login_required
def api_staff_tasks():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    # 只有 '待接单' (已支付) 的订单才对服务员可见
    orders = conn.execute('''
        SELECT o.*, s.name as service_name, u.username as customer_name
        FROM Orders o
        JOIN Services s ON o.service_id = s.id
        JOIN Users u ON o.customer_id = u.id
        WHERE o.status = '待接单'
    ''').fetchall()
    conn.close()
    return jsonify([dict(row) for row in orders])

@app.route('/api/staff/active_order', methods=['GET'])
@login_required
def api_staff_active_order():
    if session.get('role') != 'staff':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    order = conn.execute('''
        SELECT o.*, s.name as service_name, u.username as customer_name
        FROM Orders o
        JOIN Services s ON o.service_id = s.id
        JOIN Users u ON o.customer_id = u.id
        WHERE o.staff_id = ? AND o.status = '服务中'
        LIMIT 1
    ''', (session['user_id'],)).fetchone()
    conn.close()
    return jsonify(dict(order) if order else {"status": "error", "message": "当前无执行中订单"})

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

        # 动态读取该服务类别对应的佣金比例
        # 优先级：类别配置 > 全局配置 > 默认 0.7
        category = order['service_category'] # 假设之前在 SQL 中已关联
        config_key = f'commission_rate_{category}'
        commission_rate = float(get_config(config_key, get_config('commission_rate', 0.7)))
        commission = order['total_price'] * commission_rate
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
            conn.execute('INSERT OR REPLACE INTO System_Config (key, value) VALUES (?, ?)', (key, str(value)))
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
            WHERE o.id IN ({}) AND o.status = '已完成' AND o.staff_id IS NOT NULL
        '''.format(','.join(['?'] * len(order_ids))), order_ids).fetchall()

        for order in orders_to_rollback:
            category = order['service_category']
            config_key = f'commission_rate_{category}'
            commission_rate = float(get_config(config_key, get_config('commission_rate', 0.7)))
            commission = order['total_price'] * commission_rate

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
        return jsonify({"status": "success", "message": f"已成功删除 {len(order_ids)} 个订单并同步回滚相关佣金"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/admin/all_orders', methods=['GET'])
@login_required
def api_admin_all_orders():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    orders = conn.execute('''
        SELECT o.*, s.name as service_name, u.username as staff_name, cu.username as customer_name
        FROM Orders o
        JOIN Services s ON o.service_id = s.id
        LEFT JOIN Users u ON o.staff_id = u.id
        LEFT JOIN Users cu ON o.customer_id = cu.id
        ORDER BY o.created_at DESC
    ''').fetchall()
    conn.close()
    return jsonify([dict(row) for row in orders])

@app.route('/api/admin/stats', methods=['GET'])
@login_required
def api_admin_stats():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    total_orders = conn.execute('SELECT count(*) FROM Orders').fetchone()[0]
    total_revenue = conn.execute('SELECT sum(total_price) FROM Orders WHERE status = \'已完成\'').fetchone()[0] or 0
    conn.close()
    return jsonify({
        "total_orders": total_orders,
        "total_revenue": total_revenue
    })

@app.route('/api/admin/demand_analysis', methods=['GET'])
@login_required
def api_admin_demand_analysis():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    res = conn.execute('''
        SELECT s.category, s.name, count(o.id) as order_count, sum(o.total_price) as revenue
        FROM Services s
        JOIN Orders o ON s.id = o.service_id
        GROUP BY s.id
        ORDER BY order_count DESC
    ''').fetchall()
    conn.close()

    if not res: return jsonify([])

    max_count = max([r['order_count'] for r in res])
    return jsonify([
        {**dict(r), "heat": round((r['order_count'] / max_count) * 100)} for r in res
    ])

@app.route('/api/admin/staff/update', methods=['POST'])
@login_required
def api_admin_staff_update():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403
    data = request.json
    try:
        conn = get_db_connection()
        # 更新 Users 表（如果需要更新姓名/账号，但通常只更新档案）
        # 更新 Staff_Profiles 表
        conn.execute('''
            UPDATE Staff_Profiles
            SET skills = ?, certs = ?
            WHERE user_id = ?
        ''', (data['skills'], data['certs'], data['user_id']))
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

@app.route('/api/admin/staff', methods=['GET'])

@login_required
def api_admin_staff():
    if session.get('role') != 'admin':
        return jsonify({"status": "error", "message": "无权访问"}), 403

    conn = get_db_connection()
    staff = conn.execute('''
        SELECT u.username, u.id as user_id, sp.skills, sp.certs, sp.status, sp.balance
        FROM Users u
        LEFT JOIN Staff_Profiles sp ON u.id = sp.user_id
        WHERE u.role = 'staff'
    ''').fetchall()
    conn.close()
    return jsonify([dict(row) for row in staff])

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
        # 状态映射：为了防止乱码，数据库存储数字代码，前端映射文字
        # 0: 空闲, 1: 忙碌, 2: 休息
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
        JOIN Services s ON o.service_id = s.id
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

@app.route('/api/profile')
@login_required
def api_profile():
    conn = get_db_connection()
    # 假设 Users 表中有 company_id，我们需要关联公司表或直接返回 ID，
    # 为了兼容前端 profile.html 的 company_name 和 expiry_date，我们进行查询
    user = conn.execute('''
        SELECT u.username, u.role, u.company_id,
               (SELECT name FROM Companies WHERE id = u.company_id) as company_name,
               u.expiry_date
        FROM Users u
        WHERE u.id = ?
    ''', (session['user_id'],)).fetchone()
    conn.close()
    return jsonify({
        "username": user['username'] if user else '未知',
        "role": user['role'] if user else 'unknown',
        "company_name": user['company_name'] if user and user['company_name'] else '未绑定公司',
        "expiry_date": user['expiry_date'] if user and user['expiry_date'] else '永久'
    })

if __name__ == '__main__':
    app.run(host='0.0.0.0', debug=True, port=8000)
