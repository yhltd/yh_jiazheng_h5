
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

        # 3. 导出人员档案
        if target_staff = 'staff'
        if target in ['all', target_staff]:
            staff = conn.execute('''
                SELECT u.username, u.id as user_id, sp.skills, sp.certs, sp.status, sp.balance
                FROM Users u
                LEFT JOIN Staff_Profiles sp ON u.id = sp.user_id
                WHERE u.role = 'staff'
            ''').fetchall()
            export_data['staff'] = [dict(row) for row in staff]

        # 4. 导出订单记录
        if target in ['all', 'orders']:
            orders = conn.execute('SELECT * FROM Orders').fetchall()
            export_data['orders'] = [dict(row) for row in orders]

        conn.close()

        if not export_data:
            return jsonify({"status": "error", "message": "没有可导出的数据"}), 404

        return jsonify({
            "status": "success",
            "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            "data": export_data
        }), 200

    except Exception as e:
        if conn: conn.close()
        return jsonify({"status": "error", "message": str(e)}), 500
