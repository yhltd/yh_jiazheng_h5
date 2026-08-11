import sqlite3

def update_db():
    db_path = 'D:/yh_soft/yh_jiazheng_h5/code/db/yh_jxc_easyH5.db'
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # Add phone column
    try:
        cursor.execute('ALTER TABLE Users ADD COLUMN phone TEXT')
        print('Added phone column')
    except sqlite3.OperationalError:
        print('Phone column already exists')
        
    # Add email column
    try:
        cursor.execute('ALTER TABLE Users ADD COLUMN email TEXT')
        print('Added email column')
    except sqlite3.OperationalError:
        print('Email column already exists')
        
    # Create Verification_Codes table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS Verification_Codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target TEXT NOT NULL,
            code TEXT NOT NULL,
            type TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            expired_at DATETIME NOT NULL
        )
    ''')
    print('Verification_Codes table ready')
    
    conn.commit()
    conn.close()

if __name__ == "__main__":
    update_db()
