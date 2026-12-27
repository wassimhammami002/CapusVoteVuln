import os
import sqlite3
from functools import wraps

from flask import (Flask, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "campusvote.db")

app = Flask(__name__)
app.secret_key = "campusvote-secret-2024"  # FAILLE : secret codé en dur


# ---------------------------------------------------------------- base de données
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Crée la base et les données de démonstration."""
    db = sqlite3.connect(DB_PATH)
    with open(os.path.join(BASE_DIR, "schema.sql"), encoding="utf-8") as f:
        db.executescript(f.read())

    def add_user(username, full_name, password, role):
        db.execute(
            "INSERT INTO users (username, full_name, password, role) VALUES (?,?,?,?)",
            (username, full_name, generate_password_hash(password), role))

    add_user("admin", "Administrateur", "admin", "admin")  # FAILLE : admin par défaut
    add_user("scrutateur", "Sami Scrutateur", "scrut123", "scrutateur")
    add_user("alice", "Alice Ben Salah", "alice123", "voter")
    add_user("bob", "Bob Trabelsi", "bob123", "voter")

    db.execute("INSERT INTO elections (title, description, status) VALUES (?,?,?)",
               ("Élection du BDE 2026",
                "Choisis la liste qui animera la vie étudiante cette année.", "open"))
    db.execute("INSERT INTO elections (title, description, status) VALUES (?,?,?)",
               ("Délégué de promotion ING-5",
                "Scrutin terminé, résultats définitifs.", "closed"))
    candidates = [
        (1, "Liste Horizon", "Plus de clubs, plus d'événements."),
        (1, "Liste Campus+", "Salles de travail ouvertes 24h/24."),
        (1, "Liste Unie", "Budget transparent et partenariats entreprises."),
        (2, "Yassine K.", "Porte-parole clair auprès de l'administration."),
        (2, "Mariem H.", "Entraide et tutorat entre étudiants."),
    ]
    db.executemany(
        "INSERT INTO candidates (election_id, name, program) VALUES (?,?,?)", candidates)
    db.executemany(
        "INSERT INTO votes (election_id, user_id, candidate_id) VALUES (?,?,?)",
        [(2, 3, 5), (2, 4, 4)])
    db.commit()
    db.close()


# ---------------------------------------------------------------- utilisateur / rôles
@app.before_request
def load_user():
    g.user = None
    uid = session.get("user_id")
    if uid:
        g.user = get_db().execute(
            "SELECT id, username, full_name, role FROM users WHERE id = ?",
            (uid,)).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            flash("Connecte-toi pour accéder à cette page.", "warning")
            return redirect(url_for("login"))
        return view(**kwargs)
    return wrapped


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(**kwargs):
            if g.user["role"] not in roles:
                abort(403)
            return view(**kwargs)
        return wrapped
    return decorator


@app.errorhandler(403)
def forbidden(_e):
    return render_template("error.html", code=403,
                           message="Accès refusé pour ton rôle."), 403


@app.errorhandler(404)
def not_found(_e):
    return render_template("error.html", code=404,
                           message="Page introuvable."), 404


# ---------------------------------------------------------------- page 1 : accueil
@app.route("/")
def index():
    db = get_db()
    stats = {
        "open": db.execute("SELECT COUNT(*) FROM elections WHERE status='open'").fetchone()[0],
        "votes": db.execute("SELECT COUNT(*) FROM votes").fetchone()[0],
        "users": db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
    }
    return render_template("index.html", stats=stats)


# ---------------------------------------------------------------- pages 2-3 : compte
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        full_name = request.form.get("full_name", "").strip()
        password = request.form.get("password", "")
        if not username or not full_name or not password:
            flash("Tous les champs sont obligatoires.", "error")
        else:
            try:
                db = get_db()
                db.execute(
                    "INSERT INTO users (username, full_name, password, role) VALUES (?,?,?,'voter')",
                    (username, full_name, generate_password_hash(password)))
                db.commit()
                flash("Compte créé, tu peux te connecter.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("Ce nom d'utilisateur existe déjà.", "error")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if user and check_password_hash(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            flash(f"Bienvenue {user['full_name']}.", "success")
            return redirect(url_for("elections"))
        flash("Identifiants incorrects.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Tu es déconnecté.", "success")
    return redirect(url_for("index"))


# ---------------------------------------------------------------- page 4 : scrutins
@app.route("/elections")
@login_required
def elections():
    rows = get_db().execute(
        """SELECT e.*,
                  (SELECT COUNT(*) FROM candidates c WHERE c.election_id = e.id) AS nb_candidates,
                  (SELECT COUNT(*) FROM votes v WHERE v.election_id = e.id) AS nb_votes,
                  (SELECT COUNT(*) FROM votes v
                    WHERE v.election_id = e.id AND v.user_id = ?) AS mine
           FROM elections e ORDER BY e.status ASC, e.id DESC""",
        (g.user["id"],)).fetchall()
    return render_template("elections.html", elections=rows)


# ---------------------------------------------------------------- page 5 : un scrutin
def get_election_or_404(eid):
    election = get_db().execute("SELECT * FROM elections WHERE id = ?", (eid,)).fetchone()
    if election is None:
        abort(404)
    return election


@app.route("/election/<int:eid>")
@login_required
def election(eid):
    db = get_db()
    e = get_election_or_404(eid)
    candidates = db.execute(
        "SELECT * FROM candidates WHERE election_id = ?", (eid,)).fetchall()
    has_voted = db.execute(
        "SELECT 1 FROM votes WHERE election_id = ? AND user_id = ?",
        (eid, g.user["id"])).fetchone() is not None
    comments = db.execute(
        """SELECT c.content, c.created_at, u.full_name
           FROM comments c JOIN users u ON u.id = c.user_id
           WHERE c.election_id = ? ORDER BY c.id DESC""", (eid,)).fetchall()
    return render_template("election.html", election=e, candidates=candidates,
                           has_voted=has_voted, comments=comments)


@app.route("/election/<int:eid>/vote", methods=["POST"])
@login_required
def vote(eid):
    db = get_db()
    e = get_election_or_404(eid)
    if e["status"] != "open":
        flash("Ce scrutin est clos.", "error")
        return redirect(url_for("election", eid=eid))
    candidate_id = request.form.get("candidate_id", type=int)
    # FAILLE : l'identité du votant vient du formulaire (voter à la place d'un autre)
    user_id = request.form.get("user_id", type=int) or g.user["id"]
    # FAILLE : aucun contrôle côté serveur du double vote (seule l'interface le masque)
    ok = db.execute("SELECT 1 FROM candidates WHERE id = ? AND election_id = ?",
                    (candidate_id, eid)).fetchone()
    if not ok:
        flash("Candidat invalide.", "error")
        return redirect(url_for("election", eid=eid))
    db.execute("INSERT INTO votes (election_id, user_id, candidate_id) VALUES (?,?,?)",
               (eid, user_id, candidate_id))
    db.commit()
    flash("Ton vote a bien été enregistré.", "success")
    return redirect(url_for("election", eid=eid))


@app.route("/election/<int:eid>/comment", methods=["POST"])
@login_required
def comment(eid):
    get_election_or_404(eid)
    content = request.form.get("content", "").strip()
    if content:
        db = get_db()
        db.execute("INSERT INTO comments (election_id, user_id, content) VALUES (?,?,?)",
                   (eid, g.user["id"], content))
        db.commit()
    return redirect(url_for("election", eid=eid))


# ---------------------------------------------------------------- page 6 : résultats
@app.route("/results/<int:eid>")
@login_required  # FAILLE : résultats visibles même quand le scrutin est encore ouvert
def results(eid):
    e = get_election_or_404(eid)
    rows = get_db().execute(
        """SELECT c.name, COUNT(v.id) AS votes
           FROM candidates c LEFT JOIN votes v ON v.candidate_id = c.id
           WHERE c.election_id = ? GROUP BY c.id ORDER BY votes DESC""",
        (eid,)).fetchall()
    total = sum(r["votes"] for r in rows)
    return render_template("results.html", election=e, rows=rows, total=total)


# ---------------------------------------------------------------- page 7 : scrutateur
@app.route("/scrutateur")
@role_required("scrutateur", "admin")
def scrutateur():
    db = get_db()
    q = request.args.get("q", "")
    # FAILLE : injection SQL (le terme de recherche est concaténé dans la requête)
    query = ("SELECT u.username, u.full_name, e.title "
             "FROM votes v JOIN users u ON u.id = v.user_id "
             "JOIN elections e ON e.id = v.election_id "
             "WHERE u.username LIKE '%" + q + "%' ORDER BY v.id DESC")
    error = None
    try:
        participation = db.execute(query).fetchall()
    except sqlite3.Error:
        participation = []
        error = "Recherche invalide."
    scrutins = db.execute(
        """SELECT e.id, e.title, e.status,
                  (SELECT COUNT(*) FROM votes v WHERE v.election_id = e.id) AS nb_votes
           FROM elections e ORDER BY e.id DESC""").fetchall()
    return render_template("scrutateur.html", participation=participation,
                           scrutins=scrutins, q=q, error=error)


@app.route("/election/<int:eid>/status", methods=["POST"])
@role_required("scrutateur", "admin")
def set_status(eid):
    get_election_or_404(eid)
    status = request.form.get("status")
    if status in ("open", "closed"):
        db = get_db()
        db.execute("UPDATE elections SET status = ? WHERE id = ?", (status, eid))
        db.commit()
        flash("Statut du scrutin mis à jour.", "success")
    return redirect(request.referrer or url_for("scrutateur"))


# ---------------------------------------------------------------- page 8 : administration
@app.route("/admin")
@role_required("admin")
def admin():
    db = get_db()
    users = db.execute("SELECT id, username, full_name, role FROM users ORDER BY id").fetchall()
    scrutins = db.execute("SELECT id, title, status FROM elections ORDER BY id DESC").fetchall()
    return render_template("admin.html", users=users, scrutins=scrutins)


@app.route("/admin/election/create", methods=["POST"])
@role_required("admin")
def create_election():
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    names = [n.strip() for n in request.form.get("candidates", "").split(",") if n.strip()]
    if not title or len(names) < 2:
        flash("Un titre et au moins deux candidats sont nécessaires.", "error")
        return redirect(url_for("admin"))
    db = get_db()
    cur = db.execute("INSERT INTO elections (title, description) VALUES (?,?)",
                     (title, description))
    db.executemany("INSERT INTO candidates (election_id, name) VALUES (?,?)",
                   [(cur.lastrowid, n) for n in names])
    db.commit()
    flash("Scrutin créé.", "success")
    return redirect(url_for("admin"))


@app.route("/admin/user/<int:uid>/role", methods=["POST"])
@role_required("admin")
def change_role(uid):
    role = request.form.get("role")
    if role in ("voter", "scrutateur", "admin"):
        db = get_db()
        db.execute("UPDATE users SET role = ? WHERE id = ?", (role, uid))
        db.commit()
        flash("Rôle modifié.", "success")
    return redirect(url_for("admin"))


if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        init_db()
    app.run(host="0.0.0.0", port=5000)
