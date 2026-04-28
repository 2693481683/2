from flask import Flask, render_template, request, redirect, url_for, flash
from datetime import datetime
import sqlite3
import os

app = Flask(__name__)
app.secret_key = 'library_management_system_secret_key_2026'

DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'library.db')

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            author TEXT NOT NULL,
            isbn TEXT,
            publisher TEXT,
            publish_date TEXT,
            quantity INTEGER NOT NULL DEFAULT 1,
            available INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS readers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT,
            email TEXT,
            address TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS borrow_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id INTEGER NOT NULL,
            reader_id INTEGER NOT NULL,
            borrow_date TEXT NOT NULL,
            return_date TEXT,
            status TEXT DEFAULT 'borrowed',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (book_id) REFERENCES books (id),
            FOREIGN KEY (reader_id) REFERENCES readers (id)
        )
    ''')
    
    conn.commit()
    conn.close()

@app.route('/')
def index():
    conn = get_db_connection()
    
    books_count = conn.execute('SELECT COUNT(*) as count FROM books').fetchone()['count']
    readers_count = conn.execute('SELECT COUNT(*) as count FROM readers').fetchone()['count']
    borrowed_count = conn.execute('SELECT COUNT(*) as count FROM borrow_records WHERE status = "borrowed"').fetchone()['count']
    available_count = conn.execute('SELECT SUM(available) as count FROM books').fetchone()['count'] or 0
    
    recent_borrows = conn.execute('''
        SELECT br.*, b.title as book_title, r.name as reader_name
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        JOIN readers r ON br.reader_id = r.id
        ORDER BY br.created_at DESC
        LIMIT 5
    ''').fetchall()
    
    conn.close()
    
    return render_template('index.html', 
                         books_count=books_count,
                         readers_count=readers_count,
                         borrowed_count=borrowed_count,
                         available_count=available_count,
                         recent_borrows=recent_borrows)

@app.route('/books')
def book_list():
    conn = get_db_connection()
    books = conn.execute('SELECT * FROM books ORDER BY created_at DESC').fetchall()
    conn.close()
    return render_template('book_list.html', books=books)

@app.route('/books/add', methods=['GET', 'POST'])
def add_book():
    if request.method == 'POST':
        title = request.form['title']
        author = request.form['author']
        isbn = request.form['isbn']
        publisher = request.form['publisher']
        publish_date = request.form['publish_date']
        quantity = int(request.form['quantity'])
        
        if not title or not author:
            flash('图书名称和作者为必填项！', 'error')
            return redirect(url_for('add_book'))
        
        conn = get_db_connection()
        conn.execute('''
            INSERT INTO books (title, author, isbn, publisher, publish_date, quantity, available)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (title, author, isbn, publisher, publish_date, quantity, quantity))
        conn.commit()
        conn.close()
        
        flash('图书信息添加成功！', 'success')
        return redirect(url_for('book_list'))
    
    return render_template('add_book.html')

@app.route('/readers')
def reader_list():
    conn = get_db_connection()
    readers = conn.execute('SELECT * FROM readers ORDER BY created_at DESC').fetchall()
    conn.close()
    return render_template('reader_list.html', readers=readers)

@app.route('/readers/add', methods=['GET', 'POST'])
def add_reader():
    if request.method == 'POST':
        name = request.form['name']
        phone = request.form['phone']
        email = request.form['email']
        address = request.form['address']
        
        if not name:
            flash('读者姓名为必填项！', 'error')
            return redirect(url_for('add_reader'))
        
        conn = get_db_connection()
        conn.execute('''
            INSERT INTO readers (name, phone, email, address)
            VALUES (?, ?, ?, ?)
        ''', (name, phone, email, address))
        conn.commit()
        conn.close()
        
        flash('读者注册成功！', 'success')
        return redirect(url_for('reader_list'))
    
    return render_template('add_reader.html')

@app.route('/borrow')
def borrow_list():
    conn = get_db_connection()
    borrow_records = conn.execute('''
        SELECT br.*, b.title as book_title, r.name as reader_name
        FROM borrow_records br
        JOIN books b ON br.book_id = b.id
        JOIN readers r ON br.reader_id = r.id
        ORDER BY br.created_at DESC
    ''').fetchall()
    conn.close()
    return render_template('borrow_list.html', borrow_records=borrow_records, today=datetime.now().strftime('%Y-%m-%d'))

@app.route('/borrow/add', methods=['GET', 'POST'])
def add_borrow():
    conn = get_db_connection()
    
    if request.method == 'POST':
        book_id = int(request.form['book_id'])
        reader_id = int(request.form['reader_id'])
        borrow_date = request.form['borrow_date']
        
        book = conn.execute('SELECT * FROM books WHERE id = ?', (book_id,)).fetchone()
        
        if book['available'] <= 0:
            flash('该图书库存不足，无法借阅！', 'error')
            return redirect(url_for('add_borrow'))
        
        conn.execute('''
            INSERT INTO borrow_records (book_id, reader_id, borrow_date, status)
            VALUES (?, ?, ?, 'borrowed')
        ''', (book_id, reader_id, borrow_date))
        
        conn.execute('UPDATE books SET available = available - 1 WHERE id = ?', (book_id,))
        
        conn.commit()
        conn.close()
        
        flash('借阅登记成功！', 'success')
        return redirect(url_for('borrow_list'))
    
    books = conn.execute('SELECT * FROM books WHERE available > 0').fetchall()
    readers = conn.execute('SELECT * FROM readers').fetchall()
    conn.close()
    
    return render_template('add_borrow.html', books=books, readers=readers, today=datetime.now().strftime('%Y-%m-%d'))

@app.route('/borrow/return/<int:record_id>', methods=['POST'])
def return_book(record_id):
    conn = get_db_connection()
    
    record = conn.execute('SELECT * FROM borrow_records WHERE id = ?', (record_id,)).fetchone()
    
    if not record:
        flash('借阅记录不存在！', 'error')
        return redirect(url_for('borrow_list'))
    
    if record['status'] == 'returned':
        flash('该图书已归还！', 'error')
        return redirect(url_for('borrow_list'))
    
    return_date = request.form['return_date']
    
    conn.execute('''
        UPDATE borrow_records 
        SET return_date = ?, status = 'returned' 
        WHERE id = ?
    ''', (return_date, record_id))
    
    conn.execute('UPDATE books SET available = available + 1 WHERE id = ?', (record['book_id'],))
    
    conn.commit()
    conn.close()
    
    flash('图书归还成功！', 'success')
    return redirect(url_for('borrow_list'))

@app.route('/search', methods=['GET', 'POST'])
def search_books():
    conn = get_db_connection()
    
    if request.method == 'POST':
        keyword = request.form['keyword']
        
        if not keyword:
            flash('请输入查询关键词！', 'error')
            return redirect(url_for('search_books'))
        
        books = conn.execute('''
            SELECT * FROM books 
            WHERE title LIKE ? 
            ORDER BY created_at DESC
        ''', (f'%{keyword}%',)).fetchall()
        
        conn.close()
        return render_template('search_books.html', books=books, keyword=keyword)
    
    conn.close()
    return render_template('search_books.html', books=None, keyword=None)

if __name__ == '__main__':
    init_db()
    app.run(debug=True, port=5000)
