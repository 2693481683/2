from flask import Flask, render_template, request, redirect, url_for, flash, session, g, make_response
from datetime import datetime, timedelta
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os
import openpyxl
from openpyxl.styles import Font, PatternFill
from io import BytesIO

app = Flask(__name__)
app.secret_key = 'library_management_system_advanced_2026_secret_key'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=7)

DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'library.db')

LOW_STOCK_THRESHOLD = 2
BORROW_DAYS = 30

ROLES = {
    'super_admin': '超级管理员',
    'admin': '图书管理员',
    'reader': '读者'
}

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            address TEXT,
            phone TEXT,
            description TEXT,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'reader',
            phone TEXT,
            email TEXT,
            address TEXT,
            location_id INTEGER,
            is_active INTEGER DEFAULT 1,
            last_login TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (location_id) REFERENCES locations (id)
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            author TEXT NOT NULL,
            isbn TEXT,
            publisher TEXT,
            publish_date TEXT,
            category_id INTEGER,
            location_id INTEGER,
            quantity INTEGER NOT NULL DEFAULT 1,
            available INTEGER NOT NULL DEFAULT 1,
            rfid_tag TEXT,
            description TEXT,
            price REAL,
            shelf_number TEXT,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (category_id) REFERENCES categories (id),
            FOREIGN KEY (location_id) REFERENCES locations (id)
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS borrow_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            borrow_date TEXT NOT NULL,
            due_date TEXT NOT NULL,
            return_date TEXT,
            status TEXT DEFAULT 'borrowed',
            renew_count INTEGER DEFAULT 0,
            fines REAL DEFAULT 0,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (book_id) REFERENCES books (id),
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS inventory_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_type TEXT NOT NULL,
            book_id INTEGER,
            user_id INTEGER,
            borrow_record_id INTEGER,
            message TEXT NOT NULL,
            is_read INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (book_id) REFERENCES books (id),
            FOREIGN KEY (user_id) REFERENCES users (id),
            FOREIGN KEY (borrow_record_id) REFERENCES borrow_records (id)
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS inventory_checks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            check_date TEXT NOT NULL,
            location_id INTEGER,
            category_id INTEGER,
            total_books INTEGER,
            checked_books INTEGER,
            missing_books INTEGER,
            extra_books INTEGER,
            status TEXT DEFAULT 'pending',
            notes TEXT,
            created_by INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (location_id) REFERENCES locations (id),
            FOREIGN KEY (category_id) REFERENCES categories (id),
            FOREIGN KEY (created_by) REFERENCES users (id)
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS rfid_tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tag_code TEXT NOT NULL UNIQUE,
            book_id INTEGER,
            status TEXT DEFAULT 'active',
            last_scan TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (book_id) REFERENCES books (id)
        )
    ''')
    
    cursor.execute('SELECT COUNT(*) as count FROM locations')
    if cursor.fetchone()['count'] == 0:
        cursor.execute('''
            INSERT INTO locations (name, address, description) 
            VALUES (?, ?, ?)
        ''', ('总馆', '默认地址', '系统默认场馆'))
    
    cursor.execute('SELECT COUNT(*) as count FROM categories')
    if cursor.fetchone()['count'] == 0:
        default_categories = [
            ('文学小说', '各类文学作品和小说'),
            ('科技图书', '科学技术类图书'),
            ('历史文化', '历史和文化类图书'),
            ('经济管理', '经济和管理类图书'),
            ('教材教辅', '教育教材和辅导资料'),
            ('其他', '其他分类')
        ]
        for name, desc in default_categories:
            cursor.execute('''
                INSERT INTO categories (name, description) 
                VALUES (?, ?)
            ''', (name, desc))
    
    cursor.execute('SELECT COUNT(*) as count FROM users WHERE role = ?', ('super_admin',))
    if cursor.fetchone()['count'] == 0:
        cursor.execute('''
            INSERT INTO users (username, password_hash, name, role, phone, email)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', ('admin', generate_password_hash('admin123'), '超级管理员', 'super_admin', '13800138000', 'admin@library.com'))
    
    conn.commit()
    conn.close()

def check_and_create_alerts():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    today = datetime.now().strftime('%Y-%m-%d')
    tomorrow = (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')
    
    cursor.execute('''
        SELECT br.*, b.title as book_title, u.name as user_name
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        JOIN users u ON br.user_id = u.id
        WHERE br.status = 'borrowed' AND br.due_date = ?
    ''', (tomorrow,))
    
    for record in cursor.fetchall():
        cursor.execute('''
            SELECT id FROM inventory_alerts 
            WHERE alert_type = 'due_soon' AND borrow_record_id = ?
        ''', (record['id'],))
        if not cursor.fetchone():
            cursor.execute('''
                INSERT INTO inventory_alerts (alert_type, book_id, user_id, borrow_record_id, message)
                VALUES (?, ?, ?, ?, ?)
            ''', ('due_soon', record['book_id'], record['user_id'], record['id'],
                  f'图书《{record["book_title"]}》将于明天到期，请及时归还'))
    
    cursor.execute('''
        SELECT br.*, b.title as book_title, u.name as user_name
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        JOIN users u ON br.user_id = u.id
        WHERE br.status = 'borrowed' AND br.due_date < ?
    ''', (today,))
    
    for record in cursor.fetchall():
        cursor.execute('''
            SELECT id FROM inventory_alerts 
            WHERE alert_type = 'overdue' AND borrow_record_id = ?
        ''', (record['id'],))
        if not cursor.fetchone():
            cursor.execute('''
                INSERT INTO inventory_alerts (alert_type, book_id, user_id, borrow_record_id, message)
                VALUES (?, ?, ?, ?, ?)
            ''', ('overdue', record['book_id'], record['user_id'], record['id'],
                  f'图书《{record["book_title"]}》已逾期，请尽快归还'))
    
    cursor.execute('''
        SELECT id, title, available FROM books 
        WHERE available <= ? AND is_active = 1
    ''', (LOW_STOCK_THRESHOLD,))
    
    for book in cursor.fetchall():
        cursor.execute('''
            SELECT id FROM inventory_alerts 
            WHERE alert_type = 'low_stock' AND book_id = ? AND is_read = 0
        ''', (book['id'],))
        if not cursor.fetchone():
            cursor.execute('''
                INSERT INTO inventory_alerts (alert_type, book_id, message)
                VALUES (?, ?, ?)
            ''', ('low_stock', book['id'],
                  f'图书《{book["title"]}》库存不足，当前库存：{book["available"]}本'))
    
    conn.commit()
    conn.close()

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('请先登录系统！', 'error')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user_role' not in session:
                flash('请先登录系统！', 'error')
                return redirect(url_for('login'))
            if session['user_role'] not in roles:
                flash('您没有权限访问此页面！', 'error')
                if session['user_role'] == 'reader':
                    return redirect(url_for('reader_dashboard'))
                return redirect(url_for('index'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator

@app.before_request
def load_user():
    g.user = None
    if 'user_id' in session:
        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()
        conn.close()
        g.user = user

@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('index'))
    
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        remember = request.form.get('remember', 'off')
        
        if not username or not password:
            flash('请输入用户名和密码！', 'error')
            return redirect(url_for('login'))
        
        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        conn.close()
        
        if user and check_password_hash(user['password_hash'], password):
            if not user['is_active']:
                flash('您的账号已被禁用，请联系管理员！', 'error')
                return redirect(url_for('login'))
            
            session.permanent = (remember == 'on')
            session['user_id'] = user['id']
            session['user_name'] = user['name']
            session['user_role'] = user['role']
            session['user_username'] = user['username']
            
            conn = get_db_connection()
            conn.execute('UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = ?', (user['id'],))
            conn.commit()
            conn.close()
            
            check_and_create_alerts()
            
            flash(f'欢迎回来，{user["name"]}！', 'success')
            
            if user['role'] == 'reader':
                return redirect(url_for('reader_dashboard'))
            return redirect(url_for('index'))
        else:
            flash('用户名或密码错误！', 'error')
            return redirect(url_for('login'))
    
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('您已成功退出登录！', 'success')
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if 'user_id' in session:
        return redirect(url_for('index'))
    
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        confirm_password = request.form['confirm_password']
        name = request.form['name']
        phone = request.form['phone']
        email = request.form['email']
        address = request.form['address']
        
        if not username or not password or not name:
            flash('用户名、密码和姓名为必填项！', 'error')
            return redirect(url_for('register'))
        
        if password != confirm_password:
            flash('两次输入的密码不一致！', 'error')
            return redirect(url_for('register'))
        
        if len(password) < 6:
            flash('密码长度至少为6位！', 'error')
            return redirect(url_for('register'))
        
        conn = get_db_connection()
        
        existing = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        if existing:
            conn.close()
            flash('用户名已存在，请使用其他用户名！', 'error')
            return redirect(url_for('register'))
        
        conn.execute('''
            INSERT INTO users (username, password_hash, name, role, phone, email, address)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (username, generate_password_hash(password), name, 'reader', phone, email, address))
        
        conn.commit()
        conn.close()
        
        flash('注册成功！请使用您的账号登录。', 'success')
        return redirect(url_for('login'))
    
    return render_template('register.html')

@app.route('/')
@login_required
def index():
    if session.get('user_role') == 'reader':
        return redirect(url_for('reader_dashboard'))
    
    conn = get_db_connection()
    
    books_count = conn.execute('SELECT COUNT(*) as count FROM books WHERE is_active = 1').fetchone()['count']
    users_count = conn.execute('SELECT COUNT(*) as count FROM users WHERE is_active = 1').fetchone()['count']
    readers_count = conn.execute('SELECT COUNT(*) as count FROM users WHERE role = "reader" AND is_active = 1').fetchone()['count']
    borrowed_count = conn.execute('SELECT COUNT(*) as count FROM borrow_records WHERE status = "borrowed"').fetchone()['count']
    available_count = conn.execute('SELECT SUM(available) as count FROM books WHERE is_active = 1').fetchone()['count'] or 0
    
    unread_alerts = conn.execute('''
        SELECT COUNT(*) as count FROM inventory_alerts 
        WHERE is_read = 0 AND (alert_type = 'low_stock' OR alert_type = 'overdue')
    ''').fetchone()['count']
    
    recent_borrows = conn.execute('''
        SELECT br.*, b.title as book_title, u.name as user_name
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        JOIN users u ON br.user_id = u.id
        ORDER BY br.created_at DESC
        LIMIT 10
    ''').fetchall()
    
    conn.close()
    
    return render_template('index.html',
                         books_count=books_count,
                         users_count=users_count,
                         readers_count=readers_count,
                         borrowed_count=borrowed_count,
                         available_count=available_count,
                         unread_alerts=unread_alerts,
                         recent_borrows=recent_borrows)

@app.route('/reader/dashboard')
@login_required
@role_required('reader')
def reader_dashboard():
    user_id = session['user_id']
    conn = get_db_connection()
    
    borrowed_books = conn.execute('''
        SELECT br.*, b.title as book_title, b.author, b.isbn
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        WHERE br.user_id = ? AND br.status = 'borrowed'
        ORDER BY br.due_date ASC
    ''', (user_id,)).fetchall()
    
    returned_books = conn.execute('''
        SELECT br.*, b.title as book_title, b.author
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        WHERE br.user_id = ? AND br.status = 'returned'
        ORDER BY br.return_date DESC
        LIMIT 10
    ''', (user_id,)).fetchall()
    
    unread_alerts = conn.execute('''
        SELECT COUNT(*) as count FROM inventory_alerts 
        WHERE user_id = ? AND is_read = 0
    ''', (user_id,)).fetchone()['count']
    
    today = datetime.now().strftime('%Y-%m-%d')
    overdue_count = 0
    due_soon_count = 0
    for book in borrowed_books:
        if book['due_date'] < today:
            overdue_count += 1
        else:
            due_date = datetime.strptime(book['due_date'], '%Y-%m-%d')
            if (due_date - datetime.now()).days <= 3:
                due_soon_count += 1
    
    conn.close()
    
    return render_template('reader/dashboard.html',
                         borrowed_books=borrowed_books,
                         returned_books=returned_books,
                         unread_alerts=unread_alerts,
                         overdue_count=overdue_count,
                         due_soon_count=due_soon_count)

@app.route('/books')
@login_required
@role_required('super_admin', 'admin')
def book_list():
    conn = get_db_connection()
    
    categories = conn.execute('SELECT * FROM categories ORDER BY name').fetchall()
    locations = conn.execute('SELECT * FROM locations WHERE is_active = 1 ORDER BY name').fetchall()
    
    category_id = request.args.get('category_id', '')
    location_id = request.args.get('location_id', '')
    keyword = request.args.get('keyword', '')
    
    query = '''
        SELECT b.*, c.name as category_name, l.name as location_name
        FROM books b
        LEFT JOIN categories c ON b.category_id = c.id
        LEFT JOIN locations l ON b.location_id = l.id
        WHERE b.is_active = 1
    '''
    params = []
    
    if category_id:
        query += ' AND b.category_id = ?'
        params.append(int(category_id))
    if location_id:
        query += ' AND b.location_id = ?'
        params.append(int(location_id))
    if keyword:
        query += ' AND (b.title LIKE ? OR b.author LIKE ? OR b.isbn LIKE ?)'
        keyword_param = f'%{keyword}%'
        params.extend([keyword_param, keyword_param, keyword_param])
    
    query += ' ORDER BY b.created_at DESC'
    
    books = conn.execute(query, params).fetchall()
    conn.close()
    
    return render_template('book_list.html',
                         books=books,
                         categories=categories,
                         locations=locations,
                         selected_category=category_id,
                         selected_location=location_id,
                         keyword=keyword)

@app.route('/books/add', methods=['GET', 'POST'])
@login_required
@role_required('super_admin', 'admin')
def add_book():
    conn = get_db_connection()
    
    if request.method == 'POST':
        title = request.form['title'].strip()
        author = request.form['author'].strip()
        isbn = request.form['isbn'].strip()
        publisher = request.form['publisher'].strip()
        publish_date = request.form['publish_date']
        category_id = request.form.get('category_id')
        location_id = request.form.get('location_id')
        quantity = int(request.form['quantity'])
        rfid_tag = request.form['rfid_tag'].strip()
        description = request.form['description'].strip()
        price = request.form.get('price')
        shelf_number = request.form['shelf_number'].strip()
        
        if not title or not author:
            flash('图书名称和作者为必填项！', 'error')
            categories = conn.execute('SELECT * FROM categories ORDER BY name').fetchall()
            locations = conn.execute('SELECT * FROM locations WHERE is_active = 1 ORDER BY name').fetchall()
            conn.close()
            return render_template('add_book.html', categories=categories, locations=locations)
        
        category_id = int(category_id) if category_id else None
        location_id = int(location_id) if location_id else None
        price = float(price) if price else None
        
        conn.execute('''
            INSERT INTO books (title, author, isbn, publisher, publish_date, category_id, location_id, 
                             quantity, available, rfid_tag, description, price, shelf_number)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (title, author, isbn, publisher, publish_date, category_id, location_id,
              quantity, quantity, rfid_tag, description, price, shelf_number))
        
        if rfid_tag:
            book_id = conn.execute('SELECT last_insert_rowid() as id').fetchone()['id']
            try:
                conn.execute('''
                    INSERT INTO rfid_tags (tag_code, book_id, status)
                    VALUES (?, ?, 'active')
                ''', (rfid_tag, book_id))
            except:
                pass
        
        conn.commit()
        conn.close()
        
        flash('图书信息添加成功！', 'success')
        return redirect(url_for('book_list'))
    
    categories = conn.execute('SELECT * FROM categories ORDER BY name').fetchall()
    locations = conn.execute('SELECT * FROM locations WHERE is_active = 1 ORDER BY name').fetchall()
    conn.close()
    
    return render_template('add_book.html', categories=categories, locations=locations)

@app.route('/books/edit/<int:book_id>', methods=['GET', 'POST'])
@login_required
@role_required('super_admin', 'admin')
def edit_book(book_id):
    conn = get_db_connection()
    book = conn.execute('SELECT * FROM books WHERE id = ?', (book_id,)).fetchone()
    
    if not book:
        conn.close()
        flash('图书不存在！', 'error')
        return redirect(url_for('book_list'))
    
    if request.method == 'POST':
        title = request.form['title'].strip()
        author = request.form['author'].strip()
        isbn = request.form['isbn'].strip()
        publisher = request.form['publisher'].strip()
        publish_date = request.form['publish_date']
        category_id = request.form.get('category_id')
        location_id = request.form.get('location_id')
        quantity = int(request.form['quantity'])
        rfid_tag = request.form['rfid_tag'].strip()
        description = request.form['description'].strip()
        price = request.form.get('price')
        shelf_number = request.form['shelf_number'].strip()
        
        if not title or not author:
            flash('图书名称和作者为必填项！', 'error')
            categories = conn.execute('SELECT * FROM categories ORDER BY name').fetchall()
            locations = conn.execute('SELECT * FROM locations WHERE is_active = 1 ORDER BY name').fetchall()
            conn.close()
            return render_template('edit_book.html', book=book, categories=categories, locations=locations)
        
        category_id = int(category_id) if category_id else None
        location_id = int(location_id) if location_id else None
        price = float(price) if price else None
        
        borrowed_quantity = book['quantity'] - book['available']
        new_available = max(0, quantity - borrowed_quantity)
        
        conn.execute('''
            UPDATE books SET title = ?, author = ?, isbn = ?, publisher = ?, publish_date = ?,
                           category_id = ?, location_id = ?, quantity = ?, available = ?,
                           rfid_tag = ?, description = ?, price = ?, shelf_number = ?
            WHERE id = ?
        ''', (title, author, isbn, publisher, publish_date, category_id, location_id,
              quantity, new_available, rfid_tag, description, price, shelf_number, book_id))
        
        conn.commit()
        conn.close()
        
        flash('图书信息更新成功！', 'success')
        return redirect(url_for('book_list'))
    
    categories = conn.execute('SELECT * FROM categories ORDER BY name').fetchall()
    locations = conn.execute('SELECT * FROM locations WHERE is_active = 1 ORDER BY name').fetchall()
    conn.close()
    
    return render_template('edit_book.html', book=book, categories=categories, locations=locations)

@app.route('/books/delete/<int:book_id>', methods=['POST'])
@login_required
@role_required('super_admin')
def delete_book(book_id):
    conn = get_db_connection()
    
    book = conn.execute('SELECT * FROM books WHERE id = ?', (book_id,)).fetchone()
    if not book:
        conn.close()
        flash('图书不存在！', 'error')
        return redirect(url_for('book_list'))
    
    borrowed = conn.execute('SELECT COUNT(*) as count FROM borrow_records WHERE book_id = ? AND status = "borrowed"', (book_id,)).fetchone()['count']
    if borrowed > 0:
        conn.close()
        flash('该图书还有借阅记录未归还，无法删除！', 'error')
        return redirect(url_for('book_list'))
    
    conn.execute('UPDATE books SET is_active = 0 WHERE id = ?', (book_id,))
    conn.commit()
    conn.close()
    
    flash('图书已删除！', 'success')
    return redirect(url_for('book_list'))

@app.route('/books/import', methods=['GET', 'POST'])
@login_required
@role_required('super_admin', 'admin')
def import_books():
    if request.method == 'POST':
        if 'file' not in request.files:
            flash('请选择要上传的文件！', 'error')
            return redirect(url_for('import_books'))
        
        file = request.files['file']
        if file.filename == '':
            flash('请选择要上传的文件！', 'error')
            return redirect(url_for('import_books'))
        
        if not (file.filename.endswith('.xlsx') or file.filename.endswith('.xls')):
            flash('请上传Excel文件（.xlsx或.xls格式）！', 'error')
            return redirect(url_for('import_books'))
        
        try:
            workbook = openpyxl.load_workbook(file)
            sheet = workbook.active
            
            headers = [cell.value for cell in sheet[1]] if sheet.max_row >= 1 else []
            
            required_fields = ['图书名称', '作者']
            for field in required_fields:
                if field not in headers:
                    flash(f'Excel文件缺少必填列：{field}！', 'error')
                    return redirect(url_for('import_books'))
            
            conn = get_db_connection()
            success_count = 0
            error_count = 0
            
            for row_idx in range(2, sheet.max_row + 1):
                row = sheet[row_idx]
                row_data = {headers[i]: row[i].value if i < len(row) else None for i in range(len(headers))}
                
                title = str(row_data.get('图书名称', '')).strip() if row_data.get('图书名称') else ''
                author = str(row_data.get('作者', '')).strip() if row_data.get('作者') else ''
                
                if not title or not author:
                    error_count += 1
                    continue
                
                isbn = str(row_data.get('ISBN', '')).strip() if row_data.get('ISBN') else ''
                publisher = str(row_data.get('出版社', '')).strip() if row_data.get('出版社') else ''
                publish_date = row_data.get('出版日期')
                if publish_date:
                    if isinstance(publish_date, datetime):
                        publish_date = publish_date.strftime('%Y-%m-%d')
                    else:
                        publish_date = str(publish_date)[:10]
                
                category_name = str(row_data.get('分类', '')).strip() if row_data.get('分类') else ''
                category_id = None
                if category_name:
                    category = conn.execute('SELECT id FROM categories WHERE name = ?', (category_name,)).fetchone()
                    if category:
                        category_id = category['id']
                
                location_name = str(row_data.get('场馆', '')).strip() if row_data.get('场馆') else ''
                location_id = None
                if location_name:
                    location = conn.execute('SELECT id FROM locations WHERE name = ?', (location_name,)).fetchone()
                    if location:
                        location_id = location['id']
                
                quantity = int(row_data.get('数量', 1) or 1)
                rfid_tag = str(row_data.get('RFID标签', '')).strip() if row_data.get('RFID标签') else ''
                description = str(row_data.get('简介', '')).strip() if row_data.get('简介') else ''
                price = float(row_data.get('价格')) if row_data.get('价格') else None
                shelf_number = str(row_data.get('书架号', '')).strip() if row_data.get('书架号') else ''
                
                try:
                    conn.execute('''
                        INSERT INTO books (title, author, isbn, publisher, publish_date, category_id, location_id,
                                         quantity, available, rfid_tag, description, price, shelf_number)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''', (title, author, isbn, publisher, publish_date, category_id, location_id,
                          quantity, quantity, rfid_tag, description, price, shelf_number))
                    success_count += 1
                except:
                    error_count += 1
            
            conn.commit()
            conn.close()
            
            message = f'批量导入完成！成功：{success_count}条'
            if error_count > 0:
                message += f'，失败：{error_count}条'
                flash(message, 'warning')
            else:
                flash(message, 'success')
            
            return redirect(url_for('book_list'))
            
        except Exception as e:
            flash(f'文件处理失败：{str(e)}', 'error')
            return redirect(url_for('import_books'))
    
    return render_template('import_books.html')

@app.route('/users')
@login_required
@role_required('super_admin', 'admin')
def user_list():
    conn = get_db_connection()
    
    role = request.args.get('role', '')
    keyword = request.args.get('keyword', '')
    
    query = 'SELECT * FROM users WHERE 1=1'
    params = []
    
    if role:
        query += ' AND role = ?'
        params.append(role)
    if keyword:
        query += ' AND (name LIKE ? OR username LIKE ? OR phone LIKE ? OR email LIKE ?)'
        keyword_param = f'%{keyword}%'
        params.extend([keyword_param, keyword_param, keyword_param, keyword_param])
    
    query += ' ORDER BY created_at DESC'
    
    users = conn.execute(query, params).fetchall()
    conn.close()
    
    return render_template('user_list.html', users=users, roles=ROLES, selected_role=role, keyword=keyword)

@app.route('/users/add', methods=['GET', 'POST'])
@login_required
@role_required('super_admin', 'admin')
def add_user():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        name = request.form['name'].strip()
        role = request.form['role']
        phone = request.form['phone'].strip()
        email = request.form['email'].strip()
        address = request.form['address'].strip()
        location_id = request.form.get('location_id')
        
        if not username or not password or not name:
            flash('用户名、密码和姓名为必填项！', 'error')
            return redirect(url_for('add_user'))
        
        if len(password) < 6:
            flash('密码长度至少为6位！', 'error')
            return redirect(url_for('add_user'))
        
        location_id = int(location_id) if location_id else None
        
        conn = get_db_connection()
        
        existing = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        if existing:
            conn.close()
            flash('用户名已存在！', 'error')
            return redirect(url_for('add_user'))
        
        conn.execute('''
            INSERT INTO users (username, password_hash, name, role, phone, email, address, location_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (username, generate_password_hash(password), name, role, phone, email, address, location_id))
        
        conn.commit()
        conn.close()
        
        flash('用户添加成功！', 'success')
        return redirect(url_for('user_list'))
    
    conn = get_db_connection()
    locations = conn.execute('SELECT * FROM locations WHERE is_active = 1 ORDER BY name').fetchall()
    conn.close()
    
    return render_template('add_user.html', roles=ROLES, locations=locations)

@app.route('/users/edit/<int:user_id>', methods=['GET', 'POST'])
@login_required
@role_required('super_admin', 'admin')
def edit_user(user_id):
    conn = get_db_connection()
    user = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    
    if not user:
        conn.close()
        flash('用户不存在！', 'error')
        return redirect(url_for('user_list'))
    
    if request.method == 'POST':
        name = request.form['name'].strip()
        role = request.form['role']
        phone = request.form['phone'].strip()
        email = request.form['email'].strip()
        address = request.form['address'].strip()
        location_id = request.form.get('location_id')
        is_active = request.form.get('is_active', '0') == '1'
        new_password = request.form.get('new_password', '').strip()
        
        if not name:
            flash('姓名为必填项！', 'error')
            return redirect(url_for('edit_user', user_id=user_id))
        
        location_id = int(location_id) if location_id else None
        
        if session.get('user_role') != 'super_admin' and user['role'] == 'super_admin':
            flash('您没有权限修改超级管理员信息！', 'error')
            conn.close()
            return redirect(url_for('user_list'))
        
        if new_password:
            if len(new_password) < 6:
                flash('密码长度至少为6位！', 'error')
                conn.close()
                return redirect(url_for('edit_user', user_id=user_id))
            
            conn.execute('''
                UPDATE users SET name = ?, role = ?, phone = ?, email = ?, address = ?,
                               location_id = ?, is_active = ?, password_hash = ?
                WHERE id = ?
            ''', (name, role, phone, email, address, location_id, is_active,
                  generate_password_hash(new_password), user_id))
        else:
            conn.execute('''
                UPDATE users SET name = ?, role = ?, phone = ?, email = ?, address = ?,
                               location_id = ?, is_active = ?
                WHERE id = ?
            ''', (name, role, phone, email, address, location_id, is_active, user_id))
        
        conn.commit()
        conn.close()
        
        flash('用户信息更新成功！', 'success')
        return redirect(url_for('user_list'))
    
    locations = conn.execute('SELECT * FROM locations WHERE is_active = 1 ORDER BY name').fetchall()
    conn.close()
    
    return render_template('edit_user.html', user=user, roles=ROLES, locations=locations)

@app.route('/users/delete/<int:user_id>', methods=['POST'])
@login_required
@role_required('super_admin')
def delete_user(user_id):
    conn = get_db_connection()
    
    user = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    if not user:
        conn.close()
        flash('用户不存在！', 'error')
        return redirect(url_for('user_list'))
    
    if user['id'] == session.get('user_id'):
        conn.close()
        flash('不能删除当前登录的用户！', 'error')
        return redirect(url_for('user_list'))
    
    if user['role'] == 'super_admin':
        conn.close()
        flash('不能删除超级管理员！', 'error')
        return redirect(url_for('user_list'))
    
    borrowed = conn.execute('SELECT COUNT(*) as count FROM borrow_records WHERE user_id = ? AND status = "borrowed"', (user_id,)).fetchone()['count']
    if borrowed > 0:
        conn.close()
        flash('该用户还有借阅记录未归还，无法删除！', 'error')
        return redirect(url_for('user_list'))
    
    conn.execute('UPDATE users SET is_active = 0 WHERE id = ?', (user_id,))
    conn.commit()
    conn.close()
    
    flash('用户已禁用！', 'success')
    return redirect(url_for('user_list'))

@app.route('/borrow')
@login_required
@role_required('super_admin', 'admin')
def borrow_list():
    conn = get_db_connection()
    
    status = request.args.get('status', '')
    keyword = request.args.get('keyword', '')
    
    query = '''
        SELECT br.*, b.title as book_title, b.author, b.isbn,
               u.name as user_name, u.phone, u.email
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        JOIN users u ON br.user_id = u.id
        WHERE 1=1
    '''
    params = []
    
    if status:
        query += ' AND br.status = ?'
        params.append(status)
    if keyword:
        query += ' AND (b.title LIKE ? OR u.name LIKE ? OR b.isbn LIKE ?)'
        keyword_param = f'%{keyword}%'
        params.extend([keyword_param, keyword_param, keyword_param])
    
    query += ' ORDER BY br.created_at DESC'
    
    borrow_records = conn.execute(query, params).fetchall()
    today = datetime.now().strftime('%Y-%m-%d')
    
    conn.close()
    
    return render_template('borrow_list.html',
                         borrow_records=borrow_records,
                         today=today,
                         selected_status=status,
                         keyword=keyword)

@app.route('/borrow/add', methods=['GET', 'POST'])
@login_required
@role_required('super_admin', 'admin')
def add_borrow():
    conn = get_db_connection()
    
    if request.method == 'POST':
        book_id = int(request.form['book_id'])
        user_id = int(request.form['user_id'])
        borrow_date = request.form['borrow_date']
        
        book = conn.execute('SELECT * FROM books WHERE id = ?', (book_id,)).fetchone()
        user = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
        
        if not book or book['available'] <= 0:
            flash('该图书库存不足，无法借阅！', 'error')
            return redirect(url_for('add_borrow'))
        
        if not user or not user['is_active']:
            flash('该用户不存在或已被禁用！', 'error')
            return redirect(url_for('add_borrow'))
        
        user_borrowed = conn.execute('''
            SELECT COUNT(*) as count FROM borrow_records 
            WHERE user_id = ? AND status = 'borrowed'
        ''', (user_id,)).fetchone()['count']
        
        if user_borrowed >= 5:
            flash('该用户已借阅5本图书，无法继续借阅！', 'error')
            return redirect(url_for('add_borrow'))
        
        due_date = (datetime.strptime(borrow_date, '%Y-%m-%d') + timedelta(days=BORROW_DAYS)).strftime('%Y-%m-%d')
        
        conn.execute('''
            INSERT INTO borrow_records (book_id, user_id, borrow_date, due_date, status)
            VALUES (?, ?, ?, ?, 'borrowed')
        ''', (book_id, user_id, borrow_date, due_date))
        
        conn.execute('UPDATE books SET available = available - 1 WHERE id = ?', (book_id,))
        
        conn.commit()
        conn.close()
        
        flash('借阅登记成功！', 'success')
        return redirect(url_for('borrow_list'))
    
    books = conn.execute('''
        SELECT b.*, c.name as category_name 
        FROM books b 
        LEFT JOIN categories c ON b.category_id = c.id 
        WHERE b.is_active = 1 AND b.available > 0 
        ORDER BY b.title
    ''').fetchall()
    
    users = conn.execute('''
        SELECT * FROM users 
        WHERE is_active = 1 AND role = 'reader' 
        ORDER BY name
    ''').fetchall()
    
    conn.close()
    
    return render_template('add_borrow.html',
                         books=books,
                         users=users,
                         today=datetime.now().strftime('%Y-%m-%d'))

@app.route('/borrow/return/<int:record_id>', methods=['POST'])
@login_required
@role_required('super_admin', 'admin')
def return_book(record_id):
    conn = get_db_connection()
    
    record = conn.execute('SELECT * FROM borrow_records WHERE id = ?', (record_id,)).fetchone()
    
    if not record:
        conn.close()
        flash('借阅记录不存在！', 'error')
        return redirect(url_for('borrow_list'))
    
    if record['status'] == 'returned':
        conn.close()
        flash('该图书已归还！', 'error')
        return redirect(url_for('borrow_list'))
    
    return_date = request.form.get('return_date', datetime.now().strftime('%Y-%m-%d'))
    
    fines = 0
    overdue_days = 0
    due_date = datetime.strptime(record['due_date'], '%Y-%m-%d')
    return_dt = datetime.strptime(return_date, '%Y-%m-%d')
    if return_dt > due_date:
        overdue_days = (return_dt - due_date).days
        fines = overdue_days * 0.5
    
    conn.execute('''
        UPDATE borrow_records 
        SET return_date = ?, status = 'returned', fines = fines + ?
        WHERE id = ?
    ''', (return_date, fines, record_id))
    
    conn.execute('UPDATE books SET available = available + 1 WHERE id = ?', (record['book_id'],))
    
    conn.commit()
    conn.close()
    
    if fines > 0:
        flash(f'图书归还成功！逾期{overdue_days}天，罚金：{fines}元', 'warning')
    else:
        flash('图书归还成功！', 'success')
    return redirect(url_for('borrow_list'))

@app.route('/borrow/renew/<int:record_id>', methods=['POST'])
@login_required
@role_required('super_admin', 'admin')
def renew_book(record_id):
    conn = get_db_connection()
    
    record = conn.execute('SELECT * FROM borrow_records WHERE id = ?', (record_id,)).fetchone()
    
    if not record or record['status'] != 'borrowed':
        conn.close()
        flash('借阅记录不存在或已归还！', 'error')
        return redirect(url_for('borrow_list'))
    
    if record['renew_count'] >= 2:
        conn.close()
        flash('该图书已续借2次，无法继续续借！', 'error')
        return redirect(url_for('borrow_list'))
    
    today = datetime.now().strftime('%Y-%m-%d')
    if record['due_date'] < today:
        conn.close()
        flash('该图书已逾期，无法续借！', 'error')
        return redirect(url_for('borrow_list'))
    
    new_due_date = (datetime.strptime(record['due_date'], '%Y-%m-%d') + timedelta(days=BORROW_DAYS)).strftime('%Y-%m-%d')
    
    conn.execute('''
        UPDATE borrow_records 
        SET due_date = ?, renew_count = renew_count + 1
        WHERE id = ?
    ''', (new_due_date, record_id))
    
    conn.commit()
    conn.close()
    
    flash(f'续借成功！新的到期日期：{new_due_date}', 'success')
    return redirect(url_for('borrow_list'))

@app.route('/search', methods=['GET', 'POST'])
@login_required
def search_books():
    conn = get_db_connection()
    
    categories = conn.execute('SELECT * FROM categories ORDER BY name').fetchall()
    
    if request.method == 'POST' or request.args:
        title = request.form.get('title', request.args.get('title', '')).strip()
        author = request.form.get('author', request.args.get('author', '')).strip()
        isbn = request.form.get('isbn', request.args.get('isbn', '')).strip()
        category_id = request.form.get('category_id', request.args.get('category_id', ''))
        publisher = request.form.get('publisher', request.args.get('publisher', '')).strip()
        status = request.form.get('status', request.args.get('status', ''))
        
        query = '''
            SELECT b.*, c.name as category_name, l.name as location_name
            FROM books b
            LEFT JOIN categories c ON b.category_id = c.id
            LEFT JOIN locations l ON b.location_id = l.id
            WHERE b.is_active = 1
        '''
        params = []
        
        if title:
            query += ' AND b.title LIKE ?'
            params.append(f'%{title}%')
        if author:
            query += ' AND b.author LIKE ?'
            params.append(f'%{author}%')
        if isbn:
            query += ' AND b.isbn LIKE ?'
            params.append(f'%{isbn}%')
        if category_id:
            query += ' AND b.category_id = ?'
            params.append(int(category_id))
        if publisher:
            query += ' AND b.publisher LIKE ?'
            params.append(f'%{publisher}%')
        if status == 'available':
            query += ' AND b.available > 0'
        elif status == 'unavailable':
            query += ' AND b.available = 0'
        
        query += ' ORDER BY b.title'
        
        books = conn.execute(query, params).fetchall()
        conn.close()
        
        return render_template('search_books.html',
                             books=books,
                             categories=categories,
                             search_params={
                                 'title': title,
                                 'author': author,
                                 'isbn': isbn,
                                 'category_id': category_id,
                                 'publisher': publisher,
                                 'status': status
                             })
    
    conn.close()
    return render_template('search_books.html', books=None, categories=categories, search_params=None)

@app.route('/alerts')
@login_required
def alerts():
    conn = get_db_connection()
    user_id = session['user_id']
    user_role = session.get('user_role', 'reader')
    
    if user_role in ['super_admin', 'admin']:
        alerts_list = conn.execute('''
            SELECT ia.*, b.title as book_title, u.name as user_name
            FROM inventory_alerts ia
            LEFT JOIN books b ON ia.book_id = b.id
            LEFT JOIN users u ON ia.user_id = u.id
            ORDER BY ia.created_at DESC
            LIMIT 50
        ''').fetchall()
    else:
        alerts_list = conn.execute('''
            SELECT ia.*, b.title as book_title
            FROM inventory_alerts ia
            LEFT JOIN books b ON ia.book_id = b.id
            WHERE ia.user_id = ?
            ORDER BY ia.created_at DESC
            LIMIT 50
        ''', (user_id,)).fetchall()
    
    unread_count = conn.execute('''
        SELECT COUNT(*) as count FROM inventory_alerts 
        WHERE user_id = ? AND is_read = 0
    ''', (user_id,)).fetchone()['count']
    
    conn.close()
    
    return render_template('alerts.html', alerts=alerts_list, unread_count=unread_count)

@app.route('/alerts/read/<int:alert_id>')
@login_required
def read_alert(alert_id):
    conn = get_db_connection()
    
    alert = conn.execute('SELECT * FROM inventory_alerts WHERE id = ?', (alert_id,)).fetchone()
    if alert:
        conn.execute('UPDATE inventory_alerts SET is_read = 1 WHERE id = ?', (alert_id,))
        conn.commit()
    
    conn.close()
    
    referer = request.headers.get('Referer', url_for('alerts'))
    return redirect(referer)

@app.route('/alerts/read-all')
@login_required
def read_all_alerts():
    conn = get_db_connection()
    user_id = session['user_id']
    user_role = session.get('user_role', 'reader')
    
    if user_role in ['super_admin', 'admin']:
        conn.execute('UPDATE inventory_alerts SET is_read = 1 WHERE is_read = 0')
    else:
        conn.execute('UPDATE inventory_alerts SET is_read = 1 WHERE user_id = ? AND is_read = 0', (user_id,))
    
    conn.commit()
    conn.close()
    
    flash('所有消息已标记为已读', 'success')
    return redirect(url_for('alerts'))

@app.route('/inventory/check', methods=['GET', 'POST'])
@login_required
@role_required('super_admin', 'admin')
def inventory_check():
    conn = get_db_connection()
    
    if request.method == 'POST':
        location_id = request.form.get('location_id')
        category_id = request.form.get('category_id')
        notes = request.form['notes'].strip()
        
        location_id = int(location_id) if location_id else None
        category_id = int(category_id) if category_id else None
        
        query = 'SELECT COUNT(*) as count FROM books WHERE is_active = 1'
        params = []
        
        if location_id:
            query += ' AND location_id = ?'
            params.append(location_id)
        if category_id:
            query += ' AND category_id = ?'
            params.append(category_id)
        
        total_books = conn.execute(query, params).fetchone()['count']
        
        conn.execute('''
            INSERT INTO inventory_checks (check_date, location_id, category_id, total_books, 
                                          checked_books, missing_books, extra_books, status, notes, created_by)
            VALUES (?, ?, ?, ?, 0, 0, 0, 'in_progress', ?, ?)
        ''', (datetime.now().strftime('%Y-%m-%d'), location_id, category_id, total_books, notes, session['user_id']))
        
        conn.commit()
        conn.close()
        
        flash('盘点任务已创建！', 'success')
        return redirect(url_for('inventory_check'))
    
    locations = conn.execute('SELECT * FROM locations WHERE is_active = 1 ORDER BY name').fetchall()
    categories = conn.execute('SELECT * FROM categories ORDER BY name').fetchall()
    
    checks = conn.execute('''
        SELECT ic.*, l.name as location_name, c.name as category_name, u.name as creator_name
        FROM inventory_checks ic
        LEFT JOIN locations l ON ic.location_id = l.id
        LEFT JOIN categories c ON ic.category_id = c.id
        LEFT JOIN users u ON ic.created_by = u.id
        ORDER BY ic.created_at DESC
        LIMIT 20
    ''').fetchall()
    
    conn.close()
    
    return render_template('inventory_check.html', locations=locations, categories=categories, checks=checks)

@app.route('/statistics')
@login_required
@role_required('super_admin', 'admin')
def statistics():
    conn = get_db_connection()
    
    books_count = conn.execute('SELECT COUNT(*) as count FROM books WHERE is_active = 1').fetchone()['count']
    total_quantity = conn.execute('SELECT SUM(quantity) as count FROM books WHERE is_active = 1').fetchone()['count'] or 0
    available_quantity = conn.execute('SELECT SUM(available) as count FROM books WHERE is_active = 1').fetchone()['count'] or 0
    
    readers_count = conn.execute('SELECT COUNT(*) as count FROM users WHERE role = "reader" AND is_active = 1').fetchone()['count']
    
    borrowed_count = conn.execute('SELECT COUNT(*) as count FROM borrow_records WHERE status = "borrowed"').fetchone()['count']
    returned_count = conn.execute('SELECT COUNT(*) as count FROM borrow_records WHERE status = "returned"').fetchone()['count']
    
    today = datetime.now().strftime('%Y-%m-%d')
    overdue_count = conn.execute('''
        SELECT COUNT(*) as count FROM borrow_records 
        WHERE status = 'borrowed' AND due_date < ?
    ''', (today,)).fetchone()['count']
    
    category_stats = conn.execute('''
        SELECT c.name, COUNT(b.id) as book_count, SUM(b.quantity) as total_quantity
        FROM categories c
        LEFT JOIN books b ON c.id = b.category_id AND b.is_active = 1
        GROUP BY c.id, c.name
        ORDER BY book_count DESC
    ''').fetchall()
    
    monthly_borrows = []
    for i in range(6):
        month_start = (datetime.now().replace(day=1) - timedelta(days=i*30)).replace(day=1)
        month_end = (month_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        
        count = conn.execute('''
            SELECT COUNT(*) as count FROM borrow_records
            WHERE borrow_date >= ? AND borrow_date <= ?
        ''', (month_start.strftime('%Y-%m-%d'), month_end.strftime('%Y-%m-%d'))).fetchone()['count']
        
        monthly_borrows.append({
            'month': month_start.strftime('%Y-%m'),
            'count': count
        })
    
    monthly_borrows.reverse()
    
    top_books = conn.execute('''
        SELECT b.title, b.author, COUNT(br.id) as borrow_count
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        GROUP BY b.id, b.title, b.author
        ORDER BY borrow_count DESC
        LIMIT 10
    ''').fetchall()
    
    top_readers = conn.execute('''
        SELECT u.name, u.phone, COUNT(br.id) as borrow_count
        FROM borrow_records br
        JOIN users u ON br.user_id = u.id
        GROUP BY u.id, u.name, u.phone
        ORDER BY borrow_count DESC
        LIMIT 10
    ''').fetchall()
    
    conn.close()
    
    return render_template('statistics.html',
                         books_count=books_count,
                         total_quantity=total_quantity,
                         available_quantity=available_quantity,
                         readers_count=readers_count,
                         borrowed_count=borrowed_count,
                         returned_count=returned_count,
                         overdue_count=overdue_count,
                         category_stats=category_stats,
                         monthly_borrows=monthly_borrows,
                         top_books=top_books,
                         top_readers=top_readers)

@app.route('/export/books')
@login_required
@role_required('super_admin', 'admin')
def export_books():
    conn = get_db_connection()
    
    books = conn.execute('''
        SELECT b.id, b.title, b.author, b.isbn, b.publisher, b.publish_date,
               c.name as category, l.name as location, b.quantity, b.available,
               b.rfid_tag, b.price, b.shelf_number, b.description
        FROM books b
        LEFT JOIN categories c ON b.category_id = c.id
        LEFT JOIN locations l ON b.location_id = l.id
        WHERE b.is_active = 1
        ORDER BY b.title
    ''').fetchall()
    
    conn.close()
    
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = '图书列表'
    
    headers = ['ID', '图书名称', '作者', 'ISBN', '出版社', '出版日期', 
               '分类', '场馆', '总数量', '可借数量', 'RFID标签', '价格', '书架号', '简介']
    
    header_font = Font(bold=True, size=12)
    header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
    
    for col_idx, header in enumerate(headers, 1):
        cell = sheet.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
    
    for row_idx, book in enumerate(books, 2):
        sheet.cell(row=row_idx, column=1, value=book['id'])
        sheet.cell(row=row_idx, column=2, value=book['title'])
        sheet.cell(row=row_idx, column=3, value=book['author'])
        sheet.cell(row=row_idx, column=4, value=book['isbn'] or '')
        sheet.cell(row=row_idx, column=5, value=book['publisher'] or '')
        sheet.cell(row=row_idx, column=6, value=book['publish_date'] or '')
        sheet.cell(row=row_idx, column=7, value=book['category'] or '')
        sheet.cell(row=row_idx, column=8, value=book['location'] or '')
        sheet.cell(row=row_idx, column=9, value=book['quantity'])
        sheet.cell(row=row_idx, column=10, value=book['available'])
        sheet.cell(row=row_idx, column=11, value=book['rfid_tag'] or '')
        sheet.cell(row=row_idx, column=12, value=book['price'] or 0)
        sheet.cell(row=row_idx, column=13, value=book['shelf_number'] or '')
        sheet.cell(row=row_idx, column=14, value=book['description'] or '')
    
    for col_idx in range(1, len(headers) + 1):
        sheet.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = 15
    
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    
    response = make_response(output.getvalue())
    response.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    response.headers['Content-Disposition'] = f'attachment; filename=图书列表_{datetime.now().strftime("%Y%m%d")}.xlsx'
    
    return response

@app.route('/export/borrows')
@login_required
@role_required('super_admin', 'admin')
def export_borrows():
    conn = get_db_connection()
    
    borrows = conn.execute('''
        SELECT br.id, b.title as book_title, b.author, b.isbn,
               u.name as user_name, u.phone, u.email,
               br.borrow_date, br.due_date, br.return_date, br.status,
               br.renew_count, br.fines
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        JOIN users u ON br.user_id = u.id
        ORDER BY br.created_at DESC
    ''').fetchall()
    
    conn.close()
    
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = '借阅记录'
    
    headers = ['ID', '图书名称', '作者', 'ISBN', '读者姓名', '电话', '邮箱',
               '借阅日期', '到期日期', '归还日期', '状态', '续借次数', '罚金']
    
    header_font = Font(bold=True, size=12)
    header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
    
    for col_idx, header in enumerate(headers, 1):
        cell = sheet.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
    
    for row_idx, borrow in enumerate(borrows, 2):
        status_text = '借阅中' if borrow['status'] == 'borrowed' else '已归还'
        
        sheet.cell(row=row_idx, column=1, value=borrow['id'])
        sheet.cell(row=row_idx, column=2, value=borrow['book_title'])
        sheet.cell(row=row_idx, column=3, value=borrow['author'])
        sheet.cell(row=row_idx, column=4, value=borrow['isbn'] or '')
        sheet.cell(row=row_idx, column=5, value=borrow['user_name'])
        sheet.cell(row=row_idx, column=6, value=borrow['phone'] or '')
        sheet.cell(row=row_idx, column=7, value=borrow['email'] or '')
        sheet.cell(row=row_idx, column=8, value=borrow['borrow_date'])
        sheet.cell(row=row_idx, column=9, value=borrow['due_date'])
        sheet.cell(row=row_idx, column=10, value=borrow['return_date'] or '')
        sheet.cell(row=row_idx, column=11, value=status_text)
        sheet.cell(row=row_idx, column=12, value=borrow['renew_count'])
        sheet.cell(row=row_idx, column=13, value=borrow['fines'] or 0)
    
    for col_idx in range(1, len(headers) + 1):
        sheet.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = 15
    
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    
    response = make_response(output.getvalue())
    response.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    response.headers['Content-Disposition'] = f'attachment; filename=借阅记录_{datetime.now().strftime("%Y%m%d")}.xlsx'
    
    return response

@app.route('/reader/books')
@login_required
@role_required('reader')
def reader_books():
    conn = get_db_connection()
    
    categories = conn.execute('SELECT * FROM categories ORDER BY name').fetchall()
    
    category_id = request.args.get('category_id', '')
    keyword = request.args.get('keyword', '')
    
    query = '''
        SELECT b.*, c.name as category_name
        FROM books b
        LEFT JOIN categories c ON b.category_id = c.id
        WHERE b.is_active = 1
    '''
    params = []
    
    if category_id:
        query += ' AND b.category_id = ?'
        params.append(int(category_id))
    if keyword:
        query += ' AND (b.title LIKE ? OR b.author LIKE ? OR b.isbn LIKE ?)'
        keyword_param = f'%{keyword}%'
        params.extend([keyword_param, keyword_param, keyword_param])
    
    query += ' ORDER BY b.title'
    
    books = conn.execute(query, params).fetchall()
    conn.close()
    
    return render_template('reader/books.html',
                         books=books,
                         categories=categories,
                         selected_category=category_id,
                         keyword=keyword)

@app.route('/reader/borrows')
@login_required
@role_required('reader')
def reader_borrows():
    conn = get_db_connection()
    user_id = session['user_id']
    
    borrowed_books = conn.execute('''
        SELECT br.*, b.title as book_title, b.author, b.isbn
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        WHERE br.user_id = ? AND br.status = 'borrowed'
        ORDER BY br.due_date ASC
    ''', (user_id,)).fetchall()
    
    returned_books = conn.execute('''
        SELECT br.*, b.title as book_title, b.author
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        WHERE br.user_id = ? AND br.status = 'returned'
        ORDER BY br.return_date DESC
        LIMIT 20
    ''', (user_id,)).fetchall()
    
    conn.close()
    
    return render_template('reader/borrows.html',
                         borrowed_books=borrowed_books,
                         returned_books=returned_books,
                         today=datetime.now().strftime('%Y-%m-%d'))

@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    conn = get_db_connection()
    user = conn.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()
    
    if request.method == 'POST':
        name = request.form['name'].strip()
        phone = request.form['phone'].strip()
        email = request.form['email'].strip()
        address = request.form['address'].strip()
        new_password = request.form.get('new_password', '').strip()
        
        if not name:
            flash('姓名为必填项！', 'error')
            conn.close()
            return redirect(url_for('profile'))
        
        if new_password:
            if len(new_password) < 6:
                flash('密码长度至少为6位！', 'error')
                conn.close()
                return redirect(url_for('profile'))
            
            conn.execute('''
                UPDATE users SET name = ?, phone = ?, email = ?, address = ?, password_hash = ?
                WHERE id = ?
            ''', (name, phone, email, address, generate_password_hash(new_password), user['id']))
        else:
            conn.execute('''
                UPDATE users SET name = ?, phone = ?, email = ?, address = ?
                WHERE id = ?
            ''', (name, phone, email, address, user['id']))
        
        conn.commit()
        conn.close()
        
        flash('个人信息更新成功！', 'success')
        return redirect(url_for('profile'))
    
    conn.close()
    return render_template('profile.html', user=user)

if __name__ == '__main__':
    init_db()
    app.run(debug=True, port=5000)
