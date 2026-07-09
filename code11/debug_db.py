
import sqlite3
import os

DB_PATH = 'D:/yh_soft/yh_jiazheng_h5/code/db/yh_jxc_easyH5.db'

def debug():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    print("--- 1. Check user01 status ---")
    user01 = cursor.execute("SELECT id, username, role FROM Users WHERE username = 'user01'").fetchone()
    if user01:
        print(f"User01: ID={user01['id']}, Role={user01['role']}")
    else:
        print("User01 not found")

    print("\n--- 2. All Users and Roles ---")
    users = cursor.execute("SELECT id, username, role FROM Users").fetchall()
    for u in users:
        print(f"ID: {u['id']}, Name: {u['username']}, Role: {u['role']}")

    print("\n--- 3. Staff Profiles mapping ---")
    profiles = cursor.execute("SELECT * FROM Staff_Profiles").fetchall()
    for p in profiles:
        print(f"Profile ID: {p['user_id']}, Skills: {p['skills']}")

    print("\n--- 4. Result of current API query ---")
    result = cursor.execute('''
        SELECT u.username, u.role
        FROM Users u
        JOIN Staff_Profiles sp ON u.id = sp.user_id
        WHERE u.role = 'staff'
    ''').fetchall()
    for r in result:
        print(f"Matched Staff: {r['username']} (Role: {r['role']})")

    conn.close()

if __name__ == '__main__':
    debug()
