import os
import json
from flask import Flask, render_template, request, redirect, url_for, flash, session
import firebase_admin
from firebase_admin import credentials, firestore, storage

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'default-fallback-key')

# ---------------- Firebase Initialization ----------------
# Option 1: Load from local JSON (For development)
# Option 2: Load from Environment Variable (For online deployment)
if os.environ.get('FIREBASE_CREDENTIALS'):
    cred_json = json.loads(os.environ.get('FIREBASE_CREDENTIALS'))
    cred = credentials.Certificate(cred_json)
else:
    cred = credentials.Certificate("serviceAccountKey.json")

firebase_admin.initialize_app(cred, {
    'storageBucket': os.environ.get('FIREBASE_STORAGE_BUCKET', 'your-project-id.appspot.com')
})

db = firestore.client()
bucket = storage.bucket()

# ---------------- Routes ----------------
@app.route('/')
def home():
    search_query = request.args.get('search', '').lower()
    
    # Query verified items from Firestore
    items_ref = db.collection('items')
    query = items_ref.where('verification_status', 'in', ['Verified', 'Claimed']).stream()
    
    items = []
    for doc in query:
        item = doc.to_dict()
        item['id'] = doc.id
        if search_query:
            if search_query in item.get('title', '').lower() or search_query in item.get('description', '').lower():
                items.append(item)
        else:
            items.append(item)
            
    return render_template('home.html', items=items, query=search_query)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password'] # Note: For production auth, use Firebase Auth REST API
        is_admin = 'is_admin' in request.form

        # Check if user exists
        users_ref = db.collection('users')
        existing = users_ref.where('username', '==', username).get()
        if existing:
            flash('Username already registered.', 'error')
            return redirect(url_for('register'))

        users_ref.add({
            'username': username,
            'email': email,
            'password': password,
            'is_admin': is_admin
        })
        
        flash('Account created successfully! Please sign in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        users_ref = db.collection('users')
        query = users_ref.where('username', '==', username).where('password', '==', password).get()
        
        if query:
            user_data = query[0].to_dict()
            session['user_id'] = query[0].id
            session['username'] = user_data['username']
            session['is_admin'] = user_data.get('is_admin', False)
            flash(f"Welcome back, {user_data['username']}!", 'success')
            return redirect(url_for('admin_dashboard' if session['is_admin'] else 'home'))
            
        flash('Invalid username or password.', 'error')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully.', 'info')
    return redirect(url_for('home'))

@app.route('/report', methods=['GET', 'POST'])
def report():
    if 'user_id' not in session:
        flash('Please login to report an item.', 'info')
        return redirect(url_for('login'))

    if request.method == 'POST':
        file = request.files.get('photo')
        image_url = None

        if file and file.filename != '':
            blob = bucket.blob(f"uploads/{file.filename}")
            blob.upload_from_file(file)
            blob.make_public()
            image_url = blob.public_url

        db.collection('items').add({
            'title': request.form['title'],
            'description': request.form['description'],
            'category': request.form['category'],
            'status': request.form['status'],
            'image_url': image_url,
            'verification_status': 'Pending',
            'user_id': session['user_id']
        })
        
        flash('Report submitted! Awaiting admin verification.', 'success')
        return redirect(url_for('home'))
    return render_template('report.html')

@app.route('/admin')
def admin_dashboard():
    if not session.get('is_admin'):
        flash('Admin access required.', 'error')
        return redirect(url_for('home'))
    
    pending_docs = db.collection('items').where('verification_status', '==', 'Pending').stream()
    pending_items = [{'id': doc.id, **doc.to_dict()} for doc in pending_docs]
    
    return render_template('admin.html', pending_items=pending_items)

@app.route('/admin/verify/<item_id>')
def verify_item(item_id):
    if not session.get('is_admin'):
        return redirect(url_for('home'))
    
    db.collection('items').document(item_id).update({'verification_status': 'Verified'})
    flash('Item verified and published live.', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/claim/<item_id>')
def claim_item(item_id):
    if 'user_id' not in session:
        flash('Please login to claim items.', 'info')
        return redirect(url_for('login'))

    db.collection('items').document(item_id).update({'verification_status': 'Claimed'})
    flash('Claim request submitted to administrators.', 'success')
    return redirect(url_for('home'))

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)