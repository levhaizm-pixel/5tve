
import os
import re
import uuid
import sqlite3
from functools import wraps

from flask import (
    Flask, request, redirect, url_for, session,
    render_template_string, send_from_directory, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
from authlib.integrations.flask_client import OAuth


app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "5TVE-change-this-secret")
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
PROFILE_FOLDER = os.path.join(UPLOAD_FOLDER, "profiles")
DATABASE = os.path.join(BASE_DIR, "5tve.db")

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(PROFILE_FOLDER, exist_ok=True)

VIDEO_EXTENSIONS = {"mp4", "webm", "mov", "m4v"}
IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}

CATEGORIES = [
    "Genel", "Eğlence", "Oyun", "Müzik",
    "Spor", "Teknoloji", "Eğitim"
]


# GOOGLE OAUTH
oauth = OAuth(app)
google = oauth.register(
    name="google",
    client_id=os.environ.get("GOOGLE_CLIENT_ID"),
    client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"}
)


# DATABASE
def db():
    con = sqlite3.connect(DATABASE)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    con = db()

    con.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS videos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        filename TEXT NOT NULL,
        owner TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS likes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        video_id INTEGER NOT NULL,
        username TEXT NOT NULL,
        UNIQUE(video_id, username)
    );

    CREATE TABLE IF NOT EXISTS comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        video_id INTEGER NOT NULL,
        username TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS subscriptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        subscriber_id INTEGER NOT NULL,
        channel_id INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(subscriber_id, channel_id),
        CHECK(subscriber_id != channel_id)
    );

    CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        recipient TEXT NOT NULL,
        actor TEXT NOT NULL,
        message TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        is_read INTEGER DEFAULT 0
    );
    """)

    user_columns = {
        row["name"] for row in con.execute("PRAGMA table_info(users)")
    }

    video_columns = {
        row["name"] for row in con.execute("PRAGMA table_info(videos)")
    }

    if "display_name" not in user_columns:
        con.execute("ALTER TABLE users ADD COLUMN display_name TEXT")

    if "email" not in user_columns:
        con.execute("ALTER TABLE users ADD COLUMN email TEXT")

    if "profile_image" not in user_columns:
        con.execute("ALTER TABLE users ADD COLUMN profile_image TEXT")

    if "category" not in video_columns:
        con.execute(
            "ALTER TABLE videos ADD COLUMN category TEXT DEFAULT 'Genel'"
        )

    con.commit()
    con.close()


init_db()


# GENERAL FUNCTIONS
def login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login"))
        return func(*args, **kwargs)
    return wrapper


def allowed_file(filename, extensions):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in extensions
    )


def current_user():
    username = session.get("user")
    if not username:
        return None

    con = db()
    user = con.execute(
        "SELECT * FROM users WHERE username=?",
        (username,)
    ).fetchone()
    con.close()
    return user


def user_info(username):
    con = db()
    user = con.execute(
        "SELECT * FROM users WHERE username=?",
        (username,)
    ).fetchone()
    con.close()
    return user


def unique_username(base):
    base = re.sub(r"[^a-zA-Z0-9_]", "", base)[:18] or "GoogleUser"
    username = base
    con = db()
    number = 1

    while con.execute(
        "SELECT id FROM users WHERE username=?",
        (username,)
    ).fetchone():
        username = f"{base}{number}"
        number += 1

    con.close()
    return username


def get_videos(user=None, category=None, search=None, owners=None):
    con = db()

    sql = "SELECT * FROM videos WHERE 1=1"
    args = []

    if category:
        sql += " AND category=?"
        args.append(category)

    if search:
        sql += " AND title LIKE ?"
        args.append("%" + search + "%")

    if owners is not None:
        if not owners:
            con.close()
            return []

        placeholders = ",".join("?" for _ in owners)
        sql += f" AND owner IN ({placeholders})"
        args.extend(owners)

    sql += " ORDER BY id DESC"
    rows = con.execute(sql, args).fetchall()

    result = []

    for row in rows:
        item = dict(row)

        item["like_count"] = con.execute(
            "SELECT COUNT(*) FROM likes WHERE video_id=?",
            (row["id"],)
        ).fetchone()[0]

        item["liked"] = False

        if user:
            item["liked"] = con.execute(
                "SELECT 1 FROM likes WHERE video_id=? AND username=?",
                (row["id"], user)
            ).fetchone() is not None

        item["comments"] = con.execute(
            """SELECT username,content FROM comments
               WHERE video_id=? ORDER BY id DESC""",
            (row["id"],)
        ).fetchall()

        result.append(item)

    con.close()
    return result


def subscriber_count(username):
    con = db()
    count = con.execute("""
        SELECT COUNT(*)
        FROM subscriptions s
        JOIN users u ON u.id=s.channel_id
        WHERE u.username=?
    """, (username,)).fetchone()[0]
    con.close()
    return count


def notification_count(username):
    con = db()
    count = con.execute(
        "SELECT COUNT(*) FROM notifications WHERE recipient=? AND is_read=0",
        (username,)
    ).fetchone()[0]
    con.close()
    return count


# DESIGN
STYLE = """
*{box-sizing:border-box}
body{
margin:0;
background:#101116;
color:#f5f5f7;
font-family:Arial,sans-serif
}
a{color:inherit;text-decoration:none}
header{
height:72px;
background:#171820;
border-bottom:1px solid #292b36;
display:flex;
align-items:center;
justify-content:space-between;
padding:0 28px;
position:sticky;
top:0;
z-index:20
}
.logo{
font-size:29px;
font-weight:900;
letter-spacing:2px;
color:#fff;
position:relative;
text-shadow:0 0 16px #a34cff
}
.logo:before,.logo:after{
content:"";
position:absolute;
height:2px;
background:#a34cff;
width:30px;
transform:rotate(-35deg);
top:5px
}
.logo:before{left:-13px}
.logo:after{right:-17px;top:27px}
nav{display:flex;gap:18px;align-items:center}
nav a:hover,.side a:hover{color:#c18aff}
.layout{display:flex;min-height:calc(100vh - 72px)}
.sidebar{
width:220px;
background:#171820;
padding:24px 14px;
flex-shrink:0;
transition:transform .25s;
z-index:15
}
.sidebar h3{
color:#999;
font-size:12px;
letter-spacing:2px;
padding-left:12px
}
.side a{
display:block;
padding:13px 14px;
border-radius:9px;
margin:4px 0
}
.side a:hover{background:#292333}
main{
padding:30px;
width:100%;
max-width:1200px;
margin:auto
}
.card{
background:#1b1d27;
border:1px solid #2a2c38;
padding:20px;
border-radius:14px;
margin:16px 0
}
input,select,textarea{
padding:13px;
margin:7px 0;
background:#252733;
color:white;
border:1px solid #414352;
border-radius:8px;
width:100%;
max-width:500px
}
button,.btn{
background:#923fff;
color:white;
border:0;
padding:12px 18px;
border-radius:8px;
cursor:pointer;
font-weight:bold
}
button:hover,.btn:hover{background:#7628d9}
video{
width:100%;
max-height:480px;
background:#000;
border-radius:10px
}
.muted,small{color:#a5a6b2}
.grid{
display:grid;
grid-template-columns:repeat(auto-fill,minmax(260px,1fr));
gap:16px
}
.category-card{
padding:25px;
background:linear-gradient(135deg,#29213a,#1c1e29);
border:1px solid #393047;
border-radius:14px;
font-size:19px;
font-weight:bold;
display:block;
transition:.2s
}
.category-card:hover{
border-color:#a34cff;
transform:translateY(-2px)
}
.auth{
max-width:420px;
margin:55px auto;
text-align:center
}
.auth input{max-width:100%}
.google{
display:block;
background:#fff;
color:#222;
margin:14px auto;
padding:12px;
border-radius:8px;
max-width:300px;
font-weight:bold
}
.profile-head{display:flex;align-items:center;gap:22px}
.avatar{
width:110px;
height:110px;
border-radius:50%;
object-fit:cover;
border:3px solid #a34cff;
cursor:pointer;
background:#292333
}
.mobile-menu{
display:none;
background:#292333;
margin-right:12px
}
.comment{
background:#292b36;
padding:12px;
border-radius:8px;
margin:8px 0
}
.notification{
padding:15px;
border-radius:10px;
background:#252733;
margin:10px 0;
border:1px solid #393047
}
@media(min-width:801px){
.sidebar{
position:fixed;
left:0;
top:72px;
height:calc(100vh - 72px);
transform:translateX(-180px);
width:220px
}
.sidebar:hover{transform:translateX(0)}
main{margin-left:40px}
}
@media(max-width:800px){
header{padding:0 14px}
.mobile-menu{display:block}
.layout{display:block}
.sidebar{
display:none;
width:250px;
position:fixed;
top:72px;
left:0;
height:calc(100vh - 72px);
overflow:auto;
box-shadow:10px 0 30px #0008
}
.sidebar.open{display:block}
main{padding:18px}
nav{gap:9px;font-size:13px}
}
"""


HEADER = """
<header>
 <div style="display:flex;align-items:center">
   <button class="mobile-menu" onclick="toggleMenu()">☰</button>
   <a class="logo" href="/">5TVE</a>
 </div>
 <nav>
   {% if user %}
     <a href="/yukle">＋ Yükle</a>
     <a href="/bildirimler">🔔 {{unread_count}}</a>
     <a href="/ayarlar">⚙ Ayarlar</a>
     <a href="/profil">Profilim</a>
     <a href="/cikis">Çıkış</a>
   {% else %}
     <a href="/giris">Giriş</a>
     <a href="/kayit">Kayıt Ol</a>
   {% endif %}
 </nav>
</header>
"""


SIDEBAR = """
<aside class="sidebar" id="sidebar">
 <h3>5TVE MENÜ</h3>
 <div class="side">
   <a href="/">⌂ Ana Sayfa</a>
   <a href="/aboneliklerim">▣ Aboneliklerim</a>
   <a href="/kategoriler">▦ Tüm kategoriler</a>
   {% for category in categories %}
     <a href="{{ url_for('category_page', category=category) }}">› {{ category }}</a>
   {% endfor %}
 </div>
</aside>
<script>
function toggleMenu(){
 document.getElementById('sidebar').classList.toggle('open');
}
</script>
"""


# PAGE SYSTEM
def page(template, **kwargs):
    username = session.get("user")

    context = {
        "style": STYLE,
        "categories": CATEGORIES,
        "user": username,
        "unread_count": notification_count(username) if username else 0,
        **kwargs
    }

    context["header"] = render_template_string(
        HEADER,
        user=context["user"],
        unread_count=context["unread_count"]
    )

    context["sidebar"] = render_template_string(
        SIDEBAR,
        categories=CATEGORIES
    )

    # FAVICON: Logo bütün sayfalara otomatik eklenir.
    template = template.replace(
        "<head>",
        '<head>\n<link rel="icon" type="image/webp" href="/static/5tveprofil.webp">',
        1
    )

    return render_template_string(template, **context)


# TEMPLATES
HOME = """
<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>5TVE</title>
<style>{{style}}</style>
</head>
<body>
{{header|safe}}
<div class="layout">
{{sidebar|safe}}
<main>
 <h1>5TVE'ye Hoş Geldin</h1>
 <p class="muted">Videoları keşfetmek için bir kategori seç.</p>

 <form method="get" action="/ara">
   <input name="q" placeholder="Video ara..." value="{{q}}">
   <button>Ara</button>
 </form>

 <h2>Kategoriler</h2>
 <div class="grid">
   {% for category in categories %}
     <a class="category-card"
        href="{{url_for('category_page',category=category)}}">
        {{category}} →
     </a>
   {% endfor %}
 </div>

 <h2>Son Videolar</h2>
 {% for v in videos %}
 <div class="card">
   <h3>{{v.title}}</h3>
   <small><a href="/kanal/{{v.owner}}">{{v.owner}}</a> · {{v.created_at}}</small>
   <video controls preload="metadata">
     <source src="/video/{{v.filename}}">
   </video>
   <p>❤️ {{v.like_count}} beğeni</p>
   <a href="/kategori/{{v.category or 'Genel'}}">#{{v.category or 'Genel'}}</a>
 </div>
 {% else %}
 <p>Henüz video yüklenmemiş.</p>
 {% endfor %}
</main>
</div>
</body>
</html>
"""


AUTH = """
<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>5TVE - {{title}}</title>
<style>{{style}}</style>
</head>
<body>
{{header|safe}}
<div class="card auth">
<h1>{{title}}</h1>
{% if error %}<p>{{error}}</p>{% endif %}
<form method="post">
<input name="username" placeholder="Kullanıcı adı"
minlength="3" maxlength="24" required>
<input name="password" type="password"
placeholder="Şifre" minlength="6" required>
<button>{{title}}</button>
</form>
<a class="google" href="/google">🌐 Google ile devam et</a>
<p><a href="/">Ana sayfa</a></p>
</div>
</body>
</html>
"""


VIDEO_LIST = """
<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{title}} - 5TVE</title>
<style>{{style}}</style>
</head>
<body>
{{header|safe}}
<div class="layout">
{{sidebar|safe}}
<main>
<h1>{{title}}</h1>

{% for v in videos %}
<div class="card">
<h2>{{v.title}}</h2>
<small><a href="/kanal/{{v.owner}}">{{v.owner}}</a> · {{v.created_at}}</small>
<video controls preload="metadata">
<source src="/video/{{v.filename}}">
</video>
<p>❤️ {{v.like_count}} beğeni</p>

{% if user %}
<form method="post" action="/begeni/{{v.id}}">
<button>❤️ Beğen / Geri al</button>
</form>
<form method="post" action="/yorum/{{v.id}}">
<input name="comment" maxlength="500"
placeholder="Yorum yaz..." required>
<button>Yorum gönder</button>
</form>
{% else %}
<a href="/giris">Beğenmek ve yorum yapmak için giriş yap</a>
{% endif %}

{% for c in v.comments %}
<div class="comment">
<b>{{c.username}}</b>
<p>{{c.content}}</p>
</div>
{% endfor %}
</div>
{% else %}
<p>Bu bölümde henüz video yok.</p>
{% endfor %}

</main>
</div>
</body>
</html>
"""


UPLOAD_PAGE = """
<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Video yükle - 5TVE</title>
<style>{{style}}</style>
</head>
<body>
{{header|safe}}
<div class="layout">
{{sidebar|safe}}
<main>
<div class="card">
<h1>Video yükle</h1>
<form method="post" enctype="multipart/form-data">
<input name="title" placeholder="Video başlığı"
maxlength="100" required>
<select name="category">
{% for c in categories %}
<option value="{{c}}">{{c}}</option>
{% endfor %}
</select>
<input type="file" name="video" accept="video/*" required>
<p class="muted">En fazla 200 MB. MP4, WEBM, MOV veya M4V.</p>
<button>Videoyu yayınla</button>
</form>
</div>
</main>
</div>
</body>
</html>
"""


PROFILE = """
<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{channel}} - 5TVE</title>
<style>{{style}}</style>
</head>
<body>
{{header|safe}}
<div class="layout">
{{sidebar|safe}}
<main>
<div class="card profile-head">
<form id="photoForm" method="post"
action="/profil-fotografi" enctype="multipart/form-data">
<label for="photo">
{% if profile_image %}
<img class="avatar" src="/profil-resmi/{{profile_image}}">
{% else %}
<div class="avatar"
style="display:grid;place-items:center;font-size:40px">👤</div>
{% endif %}
</label>
{% if is_owner %}
<input id="photo" type="file" name="photo"
accept="image/*" hidden
onchange="document.getElementById('photoForm').submit()">
{% endif %}
</form>

<div>
<h1>{{display_name}}</h1>
<p class="muted">@{{channel}}</p>
<p>{{videos|length}} video · {{subscribers}} abone</p>

{% if user and not is_owner %}
<form method="post" action="/abone-ol/{{channel}}">
{% if is_subscribed %}
<button>Abonelikten çık</button>
{% else %}
<button>＋ Abone ol</button>
{% endif %}
</form>
{% elif is_owner %}
<p class="muted">Bu senin kanalın.</p>
{% endif %}
</div>
</div>

<h2>Videolar</h2>
{% for v in videos %}
<div class="card">
<h3>{{v.title}}</h3>
<small>{{v.category or 'Genel'}}</small>
<video controls>
<source src="/video/{{v.filename}}">
</video>
<p>❤️ {{v.like_count}} beğeni</p>
</div>
{% else %}
<p>Bu kanalda henüz video yok.</p>
{% endfor %}
</main>
</div>
</body>
</html>
"""


SETTINGS = """
<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ayarlar - 5TVE</title>
<style>{{style}}</style>
</head>
<body>
{{header|safe}}
<div class="layout">
{{sidebar|safe}}
<main>
<h1>⚙ Hesap Ayarları</h1>

{% if message %}
<p>{{message}}</p>
{% endif %}

<div class="card">
<h2>Hesap bilgileri</h2>
<p>Kullanıcı adı: <b>{{account.username}}</b></p>
<p>Bağlı Gmail: <b>{{account.email or 'Google hesabı bağlı değil'}}</b></p>

<form method="post" action="/ayarlar/gorunen-ad">
<label>Görünen ad</label>
<input name="display_name"
value="{{account.display_name or account.username}}"
maxlength="40" required>
<button>Görünen adı kaydet</button>
</form>
</div>

<div class="card">
<h2>Şifre değiştir</h2>
<form method="post" action="/ayarlar/sifre">
<input type="password" name="old_password"
placeholder="Mevcut şifre" required>
<input type="password" name="new_password"
placeholder="Yeni şifre (en az 6 karakter)"
minlength="6" required>
<button>Şifreyi değiştir</button>
</form>
</div>

</main>
</div>
</body>
</html>
"""


NOTIFICATIONS_PAGE = """
<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bildirimler - 5TVE</title>
<style>{{style}}</style>
</head>
<body>
{{header|safe}}
<div class="layout">
{{sidebar|safe}}
<main>
<h1>🔔 Bildirimler</h1>
{% for n in notifications %}
<div class="notification">
<b><a href="/kanal/{{n.actor}}">@{{n.actor}}</a></b>
{{n.message}}
<p class="muted">{{n.created_at}}</p>
</div>
{% else %}
<p>Henüz bildirimin yok.</p>
{% endfor %}
</main>
</div>
</body>
</html>
"""


# HOME
@app.route("/")
def home():
    return page(
        HOME,
        q="",
        videos=get_videos(session.get("user"))[:12]
    )


@app.route("/kategoriler")
def categories_page():
    return page(
        HOME,
        q="",
        videos=get_videos(session.get("user"))[:12]
    )


@app.route("/kategori/<path:category>")
def category_page(category):
    if category not in CATEGORIES:
        abort(404)

    return page(
        VIDEO_LIST,
        title=category,
        videos=get_videos(session.get("user"), category=category)
    )


@app.route("/ara")
def search_page():
    q = request.args.get("q", "").strip()

    return page(
        VIDEO_LIST,
        title="Arama: " + q,
        videos=get_videos(session.get("user"), search=q)
    )


# REGISTER
@app.route("/kayit", methods=["GET", "POST"])
def register():
    error = ""

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not re.fullmatch(r"[A-Za-z0-9_]{3,24}", username):
            error = "Kullanıcı adı 3-24 karakter olmalı; harf, rakam ve _ kullan."

        elif len(password) < 6:
            error = "Şifre en az 6 karakter olmalı."

        else:
            con = db()

            try:
                con.execute(
                    """INSERT INTO users(username,password,display_name)
                       VALUES (?,?,?)""",
                    (username, generate_password_hash(password), username)
                )
                con.commit()
                session["user"] = username
                return redirect("/")

            except sqlite3.IntegrityError:
                error = "Bu kullanıcı adı zaten alınmış."

            finally:
                con.close()

    return page(AUTH, title="Kayıt Ol", error=error)


# LOGIN
@app.route("/giris", methods=["GET", "POST"])
def login():
    error = ""

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        con = db()
        account = con.execute(
            "SELECT * FROM users WHERE username=?",
            (username,)
        ).fetchone()
        con.close()

        if account and check_password_hash(account["password"], password):
            session.clear()
            session["user"] = username
            return redirect("/")

        error = "Kullanıcı adı veya şifre yanlış."

    return page(AUTH, title="Giriş Yap", error=error)


# GOOGLE LOGIN
@app.route("/google")
def google_login():
    if not os.environ.get("GOOGLE_CLIENT_ID") or not os.environ.get("GOOGLE_CLIENT_SECRET"):
        return "Google girişi henüz yapılandırılmadı. Render Environment ayarlarını kontrol et.", 503

    redirect_uri = os.environ.get("GOOGLE_REDIRECT_URI") or url_for(
        "google_callback", _external=True
    )

    return google.authorize_redirect(redirect_uri)


@app.route("/google/callback")
def google_callback():
    token = google.authorize_access_token()
    info = token.get("userinfo")

    if not info:
        info = google.userinfo()

    email = (info.get("email") or "").lower().strip()

    if not email:
        return "Google hesabından e-posta alınamadı.", 400

    con = db()

    account = con.execute(
        "SELECT * FROM users WHERE email=?",
        (email,)
    ).fetchone()

    if not account:
        base = email.split("@")[0]
        username = unique_username(base)

        con.execute(
            """INSERT INTO users(username,password,email,display_name)
               VALUES (?,?,?,?)""",
            (
                username,
                generate_password_hash(uuid.uuid4().hex),
                email,
                info.get("name") or username
            )
        )

        con.commit()

        account = con.execute(
            "SELECT * FROM users WHERE username=?",
            (username,)
        ).fetchone()

    con.close()

    session.clear()
    session["user"] = account["username"]

    return redirect("/")


# LOGOUT
@app.route("/cikis")
def logout():
    session.clear()
    return redirect("/")


# PROFILE
@app.route("/profil")
@login_required
def my_profile():
    return redirect(
        url_for("channel", username=session["user"])
    )


@app.route("/kanal/<username>")
def channel(username):
    account = user_info(username)

    if not account:
        abort(404)

    con = db()

    rows = con.execute(
        "SELECT * FROM videos WHERE owner=? ORDER BY id DESC",
        (username,)
    ).fetchall()

    videos = []

    for row in rows:
        item = dict(row)

        item["like_count"] = con.execute(
            "SELECT COUNT(*) FROM likes WHERE video_id=?",
            (row["id"],)
        ).fetchone()[0]

        videos.append(item)

    is_owner = session.get("user") == username
    is_subscribed = False

    if session.get("user") and not is_owner:
        is_subscribed = con.execute("""
            SELECT 1
            FROM subscriptions s
            JOIN users subscriber ON subscriber.id=s.subscriber_id
            JOIN users channel ON channel.id=s.channel_id
            WHERE subscriber.username=? AND channel.username=?
        """, (session["user"], username)).fetchone() is not None

    subscribers = con.execute("""
        SELECT COUNT(*)
        FROM subscriptions s
        JOIN users u ON u.id=s.channel_id
        WHERE u.username=?
    """, (username,)).fetchone()[0]

    con.close()

    return page(
        PROFILE,
        channel=username,
        display_name=account["display_name"] or username,
        profile_image=account["profile_image"],
        videos=videos,
        is_owner=is_owner,
        is_subscribed=is_subscribed,
        subscribers=subscribers
    )


# SUBSCRIBE / UNSUBSCRIBE
@app.route("/abone-ol/<username>", methods=["POST"])
@login_required
def subscribe(username):
    current_username = session["user"]

    if current_username == username:
        return redirect(url_for("channel", username=username))

    con = db()

    subscriber = con.execute(
        "SELECT id FROM users WHERE username=?",
        (current_username,)
    ).fetchone()

    channel_user = con.execute(
        "SELECT id FROM users WHERE username=?",
        (username,)
    ).fetchone()

    if not subscriber or not channel_user:
        con.close()
        abort(404)

    existing = con.execute(
        """SELECT id FROM subscriptions
           WHERE subscriber_id=? AND channel_id=?""",
        (subscriber["id"], channel_user["id"])
    ).fetchone()

    if existing:
        con.execute(
            "DELETE FROM subscriptions WHERE subscriber_id=? AND channel_id=?",
            (subscriber["id"], channel_user["id"])
        )
    else:
        con.execute(
            "INSERT OR IGNORE INTO subscriptions(subscriber_id,channel_id) VALUES (?,?)",
            (subscriber["id"], channel_user["id"])
        )

        con.execute(
            """INSERT INTO notifications(recipient,actor,message)
               VALUES (?,?,?)""",
            (username, current_username, "kanalına abone oldu.")
        )

    con.commit()
    con.close()

    return redirect(url_for("channel", username=username))


# MY SUBSCRIPTIONS
@app.route("/aboneliklerim")
@login_required
def my_subscriptions():
    con = db()

    subscribed = con.execute("""
        SELECT channel.username
        FROM subscriptions s
        JOIN users subscriber ON subscriber.id=s.subscriber_id
        JOIN users channel ON channel.id=s.channel_id
        WHERE subscriber.username=?
    """, (session["user"],)).fetchall()

    owners = [row["username"] for row in subscribed]

    con.close()

    return page(
        VIDEO_LIST,
        title="Aboneliklerim",
        videos=get_videos(session["user"], owners=owners)
    )


# NOTIFICATIONS
@app.route("/bildirimler")
@login_required
def notifications_page():
    con = db()

    notifications = con.execute(
        """SELECT * FROM notifications
           WHERE recipient=?
           ORDER BY id DESC LIMIT 100""",
        (session["user"],)
    ).fetchall()

    con.execute(
        "UPDATE notifications SET is_read=1 WHERE recipient=?",
        (session["user"],)
    )

    con.commit()
    con.close()

    return page(
        NOTIFICATIONS_PAGE,
        notifications=notifications
    )


# PROFILE PHOTO
@app.route("/profil-fotografi", methods=["POST"])
@login_required
def profile_photo():
    file = request.files.get("photo")

    if not file or not file.filename or not allowed_file(
        file.filename, IMAGE_EXTENSIONS
    ):
        return redirect("/profil")

    extension = file.filename.rsplit(".", 1)[1].lower()
    filename = uuid.uuid4().hex + "." + extension

    file.save(os.path.join(PROFILE_FOLDER, filename))

    con = db()
    con.execute(
        "UPDATE users SET profile_image=? WHERE username=?",
        (filename, session["user"])
    )
    con.commit()
    con.close()

    return redirect("/profil")


@app.route("/profil-resmi/<filename>")
def profile_image(filename):
    return send_from_directory(PROFILE_FOLDER, filename)


# SETTINGS
@app.route("/ayarlar")
@login_required
def settings():
    account = user_info(session["user"])

    return page(
        SETTINGS,
        account=account,
        message=request.args.get("message", "")
    )


@app.route("/ayarlar/gorunen-ad", methods=["POST"])
@login_required
def change_display_name():
    name = request.form.get("display_name", "").strip()[:40]

    if not name:
        return redirect("/ayarlar?message=Görünen+ad+boş+olamaz")

    con = db()
    con.execute(
        "UPDATE users SET display_name=? WHERE username=?",
        (name, session["user"])
    )
    con.commit()
    con.close()

    return redirect("/ayarlar?message=Görünen+ad+kaydedildi")


@app.route("/ayarlar/sifre", methods=["POST"])
@login_required
def change_password():
    old = request.form.get("old_password", "")
    new = request.form.get("new_password", "")
    account = user_info(session["user"])

    if not check_password_hash(account["password"], old):
        return redirect("/ayarlar?message=Mevcut+şifre+yanlış")

    if len(new) < 6:
        return redirect("/ayarlar?message=Yeni+şifre+en+az+6+karakter+olmalı")

    con = db()
    con.execute(
        "UPDATE users SET password=? WHERE username=?",
        (generate_password_hash(new), session["user"])
    )
    con.commit()
    con.close()

    return redirect("/ayarlar?message=Şifre+değiştirildi")


# VIDEO UPLOAD
@app.route("/yukle", methods=["GET", "POST"])
@login_required
def upload():
    if request.method == "GET":
        return page(UPLOAD_PAGE)

    title = request.form.get("title", "").strip()
    category = request.form.get("category", "Genel")
    file = request.files.get("video")

    if not title or not file or not file.filename:
        return "Başlık ve video gerekli.", 400

    if category not in CATEGORIES:
        category = "Genel"

    if not allowed_file(file.filename, VIDEO_EXTENSIONS):
        return "MP4, WEBM, MOV veya M4V kullan.", 400

    extension = file.filename.rsplit(".", 1)[1].lower()
    filename = uuid.uuid4().hex + "." + extension

    file.save(os.path.join(UPLOAD_FOLDER, filename))

    con = db()
    con.execute(
        """INSERT INTO videos(title,filename,owner,category)
           VALUES (?,?,?,?)""",
        (title, filename, session["user"], category)
    )
    con.commit()
    con.close()

    return redirect(url_for("category_page", category=category))


# VIDEO SERVING
@app.route("/video/<filename>")
def serve_video(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)


# LIKES
@app.route("/begeni/<int:video_id>", methods=["POST"])
@login_required
def like(video_id):
    con = db()

    exists = con.execute(
        "SELECT id FROM videos WHERE id=?",
        (video_id,)
    ).fetchone()

    if not exists:
        con.close()
        abort(404)

    current = con.execute(
        "SELECT id FROM likes WHERE video_id=? AND username=?",
        (video_id, session["user"])
    ).fetchone()

    if current:
        con.execute(
            "DELETE FROM likes WHERE video_id=? AND username=?",
            (video_id, session["user"])
        )
    else:
        con.execute(
            "INSERT OR IGNORE INTO likes(video_id,username) VALUES (?,?)",
            (video_id, session["user"])
        )

    con.commit()
    con.close()

    return redirect(request.referrer or "/")


# COMMENTS
@app.route("/yorum/<int:video_id>", methods=["POST"])
@login_required
def comment(video_id):
    content = request.form.get("comment", "").strip()[:500]

    con = db()

    exists = con.execute(
        "SELECT id FROM videos WHERE id=?",
        (video_id,)
    ).fetchone()

    if exists and content:
        con.execute(
            """INSERT INTO comments(video_id,username,content)
               VALUES (?,?,?)""",
            (video_id, session["user"], content)
        )
        con.commit()

    con.close()

    return redirect(request.referrer or "/")


# ERROR HANDLERS
@app.errorhandler(413)
def too_large(error):
    return "Video 200 MB sınırını aşıyor.", 413


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000))
    )
