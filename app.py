from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-this-secret-key-before-deployment"
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///online_testing.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="student")


class Test(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text, default="")
    duration = db.Column(db.Integer, default=20)
    published = db.Column(db.Boolean, default=True)
    questions = db.relationship("Question", backref="test", cascade="all, delete-orphan")


class Question(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    test_id = db.Column(db.Integer, db.ForeignKey("test.id"), nullable=False)
    text = db.Column(db.Text, nullable=False)
    options = db.relationship("Option", backref="question", cascade="all, delete-orphan")


class Option(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey("question.id"), nullable=False)
    text = db.Column(db.String(300), nullable=False)
    is_correct = db.Column(db.Boolean, default=False)


class Attempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    test_id = db.Column(db.Integer, db.ForeignKey("test.id"), nullable=False)
    score = db.Column(db.Integer, default=0)
    total = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User")
    test = db.relationship("Test")


def current_user():
    if "user_id" not in session:
        return None
    return db.session.get(User, session["user_id"])


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user():
            flash("Сначала войдите в систему.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not user:
                return redirect(url_for("login"))
            if user.role not in roles:
                flash("У вас нет доступа к этому разделу.", "warning")
                return redirect(url_for("dashboard"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


@app.context_processor
def inject_user():
    return {"logged_user": current_user()}


@app.route("/")
def index():
    user = current_user()
    if user:
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not email or len(password) < 6:
            flash("Заполните все поля. Пароль должен содержать не менее 6 символов.", "danger")
        elif User.query.filter_by(email=email).first():
            flash("Пользователь с такой почтой уже существует.", "danger")
        else:
            user = User(name=name, email=email,
                        password_hash=generate_password_hash(password), role="student")
            db.session.add(user)
            db.session.commit()
            session["user_id"] = user.id
            flash("Регистрация прошла успешно!", "success")
            return redirect(url_for("dashboard"))
    return render_template("auth.html", mode="register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password_hash, password):
            session["user_id"] = user.id
            flash("Вы успешно вошли в систему.", "success")
            return redirect(url_for("dashboard"))
        flash("Неверная электронная почта или пароль.", "danger")
    return render_template("auth.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("Вы вышли из системы.", "info")
    return redirect(url_for("index"))


@app.route("/dashboard")
@login_required
def dashboard():
    user = current_user()
    tests = Test.query.filter_by(published=True).order_by(Test.id.desc()).all()
    if user.role == "admin":
        attempts = Attempt.query.order_by(Attempt.created_at.desc()).limit(8).all()
        return render_template("admin.html", tests=Test.query.order_by(Test.id.desc()).all(),
                               attempts=attempts, students=User.query.filter_by(role="student").count())
    attempts = Attempt.query.filter_by(user_id=user.id).order_by(Attempt.created_at.desc()).all()
    return render_template("student.html", tests=tests, attempts=attempts)


@app.route("/tests/new", methods=["GET", "POST"])
@login_required
@role_required("admin")
def new_test():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        try:
            duration = max(1, int(request.form.get("duration", 20)))
        except ValueError:
            duration = 20
        question_texts = request.form.getlist("question")
        option_groups = request.form.getlist("options")
        correct_groups = request.form.getlist("correct")
        if not title:
            flash("Укажите название теста.", "danger")
            return render_template("test_form.html")
        test = Test(title=title, description=description, duration=duration, published=True)
        db.session.add(test)
        db.session.flush()
        for idx, qtext in enumerate(question_texts):
            qtext = qtext.strip()
            if not qtext:
                continue
            q = Question(test_id=test.id, text=qtext)
            db.session.add(q)
            db.session.flush()
            # Each question uses a textarea with one option per line.
            raw_options = option_groups[idx].splitlines() if idx < len(option_groups) else []
            correct_index = int(correct_groups[idx]) if idx < len(correct_groups) and correct_groups[idx].isdigit() else 0
            for oi, opt_text in enumerate([x.strip() for x in raw_options if x.strip()]):
                db.session.add(Option(question_id=q.id, text=opt_text, is_correct=(oi == correct_index)))
        db.session.commit()
        flash("Тест создан и опубликован.", "success")
        return redirect(url_for("dashboard"))
    return render_template("test_form.html")


@app.route("/tests/<int:test_id>")
@login_required
def test_detail(test_id):
    test = db.session.get(Test, test_id)
    if not test or (not test.published and current_user().role != "admin"):
        flash("Тест не найден или недоступен.", "warning")
        return redirect(url_for("dashboard"))
    return render_template("test_detail.html", test=test)


@app.route("/tests/<int:test_id>/take", methods=["GET", "POST"])
@login_required
@role_required("student")
def take_test(test_id):
    test = db.session.get(Test, test_id)
    if not test or not test.published:
        flash("Тест недоступен.", "warning")
        return redirect(url_for("dashboard"))
    questions = test.questions
    if request.method == "POST":
        score = 0
        total = len(questions)
        for question in questions:
            selected = request.form.get(str(question.id), type=int)
            correct = next((o for o in question.options if o.is_correct), None)
            if correct and selected == correct.id:
                score += 1
        attempt = Attempt(user_id=current_user().id, test_id=test.id, score=score, total=total)
        db.session.add(attempt)
        db.session.commit()
        return redirect(url_for("result", attempt_id=attempt.id))
    return render_template("take_test.html", test=test, questions=questions)


@app.route("/results/<int:attempt_id>")
@login_required
def result(attempt_id):
    attempt = db.session.get(Attempt, attempt_id)
    if not attempt or (attempt.user_id != current_user().id and current_user().role != "admin"):
        flash("Результат не найден.", "warning")
        return redirect(url_for("dashboard"))
    percent = round(attempt.score / attempt.total * 100) if attempt.total else 0
    return render_template("result.html", attempt=attempt, percent=percent)


@app.route("/results")
@login_required
@role_required("admin")
def all_results():
    attempts = Attempt.query.order_by(Attempt.created_at.desc()).all()
    return render_template("results.html", attempts=attempts)


def seed_data():
    if not User.query.filter_by(email="admin@example.com").first():
        db.session.add(User(name="Администратор", email="admin@example.com",
                            password_hash=generate_password_hash("admin123"), role="admin"))
    if not User.query.filter_by(email="student@example.com").first():
        db.session.add(User(name="Тестовый студент", email="student@example.com",
                            password_hash=generate_password_hash("student123"), role="student"))
    if Test.query.count() == 0:
        t = Test(title="Основы информационных технологий",
                 description="Пробный тест для проверки знаний по основам ИТ.", duration=15)
        db.session.add(t)
        db.session.flush()
        sample = [
            ("Что означает аббревиатура CPU?", ["Центральное процессорное устройство", "Оперативная память", "Жёсткий диск"], 0),
            ("Какой язык используется для веб-разметки?", ["Python", "HTML", "SQL"], 1),
            ("Что такое база данных?", ["Организованное хранилище данных", "Графический редактор", "Антивирус"], 0),
        ]
        for text, options, correct in sample:
            q = Question(test_id=t.id, text=text)
            db.session.add(q)
            db.session.flush()
            for i, option in enumerate(options):
                db.session.add(Option(question_id=q.id, text=option, is_correct=(i == correct)))
    db.session.commit()


with app.app_context():
    db.create_all()
    seed_data()


if __name__ == "__main__":
    app.run(debug=True)
