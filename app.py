from flask import Flask, render_template

app = Flask(__name__)

@app.route('/')
def login():
    return render_template('login.html')

@app.route('/dashboard')
def dashboard():
    return render_template('dashboard.html')

@app.route('/subscriptions')
def subscriptions():
    return render_template('subscriptions.html')

@app.route('/import')
def import_csv():
    return render_template('import.html')

@app.route('/review')
def review():
    return render_template('review.html')

@app.route('/logout')
def logout():
    return "You have been logged out. (This is a placeholder for the logout functionality.)"

if __name__ == '__main__':
    app.run(debug=True, port=5000)