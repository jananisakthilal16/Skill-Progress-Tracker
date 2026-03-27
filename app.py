import json
import os
import sqlite3
from datetime import datetime
from functools import wraps
from urllib.parse import parse_qs, urlparse

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "skill_tracker.db")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "change-this-in-production"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=False,
)


def utc_now():
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def table_columns(table_name):
    rows = get_db().execute(f"PRAGMA table_info({table_name})").fetchall()
    return {row["name"] for row in rows}


def ensure_column(table_name, column_name, definition):
    if column_name not in table_columns(table_name):
        get_db().execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")


def recalculate_skill_progress(skill_id):
    db = get_db()
    skill = db.execute(
        """
        SELECT id, source_type
        FROM skills
        WHERE id = ?
        """,
        (skill_id,),
    ).fetchone()
    if skill is None or skill["source_type"] != "playlist":
        return

    counts = db.execute(
        """
        SELECT
            COUNT(*) AS total_items,
            SUM(CASE WHEN completed_at IS NOT NULL THEN 1 ELSE 0 END) AS completed_items
        FROM playlist_videos
        WHERE skill_id = ?
        """,
        (skill_id,),
    ).fetchone()

    total_items = counts["total_items"] or 0
    completed_items = counts["completed_items"] or 0
    progress = round((completed_items / total_items) * 100) if total_items else 0
    now = utc_now()

    db.execute(
        """
        UPDATE skills
        SET progress = ?, total_items = ?, completed_items = ?, updated_at = ?
        WHERE id = ?
        """,
        (progress, total_items, completed_items, now, skill_id),
    )
    db.execute(
        """
        INSERT INTO progress_history (skill_id, progress, recorded_at)
        VALUES (?, ?, ?)
        """,
        (skill_id, progress, now),
    )
    db.commit()


def init_db():
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS skills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            skill_name TEXT NOT NULL,
            category TEXT NOT NULL,
            progress INTEGER NOT NULL CHECK(progress >= 0 AND progress <= 100),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id)
        );

        CREATE TABLE IF NOT EXISTS progress_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            skill_id INTEGER NOT NULL,
            progress INTEGER NOT NULL CHECK(progress >= 0 AND progress <= 100),
            recorded_at TEXT NOT NULL,
            FOREIGN KEY (skill_id) REFERENCES skills (id)
        );

        CREATE TABLE IF NOT EXISTS playlist_videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            skill_id INTEGER NOT NULL,
            youtube_video_id TEXT,
            title TEXT NOT NULL,
            video_url TEXT NOT NULL,
            video_index INTEGER NOT NULL,
            completed_at TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (skill_id) REFERENCES skills (id)
        );
        """
    )

    ensure_column("skills", "source_type", "TEXT NOT NULL DEFAULT 'manual'")
    ensure_column("skills", "source_url", "TEXT")
    ensure_column("skills", "total_items", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("skills", "completed_items", "INTEGER NOT NULL DEFAULT 0")
    ensure_column("users", "phone_number", "TEXT")
    ensure_column("users", "department", "TEXT")
    ensure_column("users", "college_name", "TEXT")
    ensure_column("users", "year_of_study", "TEXT")
    ensure_column("users", "birth_date", "TEXT")
    ensure_column("users", "github_link", "TEXT")
    ensure_column("users", "leetcode_link", "TEXT")

    db.execute(
        """
        UPDATE skills
        SET total_items = CASE
            WHEN total_items < 0 THEN 0
            ELSE total_items
        END,
        completed_items = CASE
            WHEN completed_items < 0 THEN 0
            ELSE completed_items
        END
        """
    )
    db.commit()


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("user_id") is None:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def normalize_text(value):
    return " ".join(value.strip().split())


def parse_progress(value):
    try:
        progress = int(value)
    except (TypeError, ValueError):
        return None
    if 0 <= progress <= 100:
        return progress
    return None


def redirect_back(default_endpoint="dashboard", **values):
    next_url = request.form.get("next_url") or request.args.get("next_url") or request.referrer
    if next_url:
        return redirect(next_url)
    return redirect(url_for(default_endpoint, **values))


def extract_playlist_id(url):
    parsed = urlparse(url)
    playlist_id = parse_qs(parsed.query).get("list", [""])[0]
    return playlist_id.strip()


def extract_playlist_details(playlist_url):
    playlist_id = extract_playlist_id(playlist_url)
    if not playlist_id:
        raise ValueError("Enter a valid YouTube playlist link.")

    try:
        from yt_dlp import YoutubeDL
    except ImportError as exc:
        raise RuntimeError(
            "Playlist import requires yt-dlp. Install dependencies from requirements.txt first."
        ) from exc

    options = {
        "extract_flat": True,
        "quiet": True,
        "skip_download": True,
        "playlistend": 500,
    }
    playlist_watch_url = f"https://www.youtube.com/playlist?list={playlist_id}"

    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(playlist_watch_url, download=False)

    entries = []
    for index, entry in enumerate(info.get("entries") or [], start=1):
        if not entry:
            continue
        video_id = entry.get("id")
        if not video_id:
            continue
        entries.append(
            {
                "youtube_video_id": video_id,
                "title": normalize_text(entry.get("title") or f"Video {index}"),
                "video_url": f"https://www.youtube.com/watch?v={video_id}&list={playlist_id}",
                "video_index": index,
            }
        )

    if not entries:
        raise ValueError("No videos were found in that playlist.")

    title = normalize_text(info.get("title") or "YouTube Playlist")
    return {"title": title, "playlist_url": playlist_watch_url, "entries": entries}


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_db().execute(
        """
        SELECT
            id,
            username,
            email,
            phone_number,
            department,
            college_name,
            year_of_study,
            birth_date,
            github_link,
            leetcode_link
        FROM users
        WHERE id = ?
        """,
        (user_id,),
    ).fetchone()


def build_dashboard_data(user_id):
    db = get_db()
    skills = db.execute(
        """
        SELECT
            id,
            skill_name,
            category,
            progress,
            created_at,
            updated_at,
            source_type,
            source_url,
            total_items,
            completed_items
        FROM skills
        WHERE user_id = ?
        ORDER BY updated_at DESC, skill_name COLLATE NOCASE ASC
        """,
        (user_id,),
    ).fetchall()

    total_skills = len(skills)
    completed_skills = sum(1 for skill in skills if skill["progress"] == 100)
    average_progress = round(
        sum(skill["progress"] for skill in skills) / total_skills, 1
    ) if total_skills else 0

    total_videos = sum(skill["total_items"] or 0 for skill in skills)
    completed_videos = sum(skill["completed_items"] or 0 for skill in skills)

    category_rows = db.execute(
        """
        SELECT category, COUNT(*) AS count
        FROM skills
        WHERE user_id = ?
        GROUP BY category
        ORDER BY count DESC, category ASC
        """,
        (user_id,),
    ).fetchall()

    history_rows = db.execute(
        """
        SELECT substr(ph.recorded_at, 1, 10) AS recorded_on, AVG(ph.progress) AS avg_progress
        FROM progress_history ph
        JOIN skills s ON s.id = ph.skill_id
        WHERE s.user_id = ?
        GROUP BY recorded_on
        ORDER BY recorded_on ASC
        """,
        (user_id,),
    ).fetchall()

    video_history_rows = db.execute(
        """
        SELECT substr(pv.completed_at, 1, 10) AS completed_on, COUNT(*) AS completed_count
        FROM playlist_videos pv
        JOIN skills s ON s.id = pv.skill_id
        WHERE s.user_id = ? AND pv.completed_at IS NOT NULL
        GROUP BY completed_on
        ORDER BY completed_on ASC
        """,
        (user_id,),
    ).fetchall()

    return {
        "skills": [dict(skill) for skill in skills],
        "stats": {
            "total_skills": total_skills,
            "completed_skills": completed_skills,
            "average_progress": average_progress,
            "total_videos": total_videos,
            "completed_videos": completed_videos,
        },
        "category_labels": [row["category"] for row in category_rows],
        "category_counts": [row["count"] for row in category_rows],
        "history_labels": [row["recorded_on"] for row in history_rows],
        "history_values": [
            round(row["avg_progress"], 1) if row["avg_progress"] is not None else 0
            for row in history_rows
        ],
        "video_history_labels": [row["completed_on"] for row in video_history_rows],
        "video_history_values": [row["completed_count"] for row in video_history_rows],
        "course_compare_labels": [skill["skill_name"] for skill in skills],
        "course_compare_values": [skill["progress"] for skill in skills],
    }


def get_skill_for_user(skill_id, user_id):
    return get_db().execute(
        """
        SELECT
            id,
            user_id,
            skill_name,
            category,
            progress,
            created_at,
            updated_at,
            source_type,
            source_url,
            total_items,
            completed_items
        FROM skills
        WHERE id = ? AND user_id = ?
        """,
        (skill_id, user_id),
    ).fetchone()


def get_playlist_videos(skill_id):
    return get_db().execute(
        """
        SELECT id, skill_id, title, video_url, video_index, completed_at
        FROM playlist_videos
        WHERE skill_id = ?
        ORDER BY video_index ASC
        """,
        (skill_id,),
    ).fetchall()


def get_skill_chart_data(skill_id):
    db = get_db()
    progress_rows = db.execute(
        """
        SELECT substr(recorded_at, 1, 10) AS recorded_on, MAX(progress) AS progress
        FROM progress_history
        WHERE skill_id = ?
        GROUP BY recorded_on
        ORDER BY recorded_on ASC
        """,
        (skill_id,),
    ).fetchall()
    completion_rows = db.execute(
        """
        SELECT substr(completed_at, 1, 10) AS completed_on, COUNT(*) AS completed_count
        FROM playlist_videos
        WHERE skill_id = ? AND completed_at IS NOT NULL
        GROUP BY completed_on
        ORDER BY completed_on ASC
        """,
        (skill_id,),
    ).fetchall()
    return {
        "progress_labels": [row["recorded_on"] for row in progress_rows],
        "progress_values": [row["progress"] for row in progress_rows],
        "completion_labels": [row["completed_on"] for row in completion_rows],
        "completion_values": [row["completed_count"] for row in completion_rows],
    }


def get_notifications(user_id, limit=12):
    db = get_db()
    progress_rows = db.execute(
        """
        SELECT
            ph.skill_id,
            s.skill_name,
            ph.progress,
            ph.recorded_at
        FROM progress_history ph
        JOIN skills s ON s.id = ph.skill_id
        WHERE s.user_id = ?
        ORDER BY ph.recorded_at DESC
        LIMIT 50
        """,
        (user_id,),
    ).fetchall()
    video_rows = db.execute(
        """
        SELECT
            pv.skill_id,
            s.skill_name,
            pv.title,
            pv.completed_at
        FROM playlist_videos pv
        JOIN skills s ON s.id = pv.skill_id
        WHERE s.user_id = ? AND pv.completed_at IS NOT NULL
        ORDER BY pv.completed_at DESC
        LIMIT 50
        """,
        (user_id,),
    ).fetchall()

    previous_progress = {}
    notifications = []
    completed_skills = set()

    for row in reversed(progress_rows):
        previous = previous_progress.get(row["skill_id"])
        previous_progress[row["skill_id"]] = row["progress"]
        if previous is None:
            continue
        if row["progress"] > previous:
            notifications.append(
                {
                    "kind": "progress",
                    "title": row["skill_name"],
                    "message": f"Progress increased from {previous}% to {row['progress']}%.",
                    "created_at": row["recorded_at"],
                }
            )
        if row["progress"] == 100 and row["skill_id"] not in completed_skills:
            completed_skills.add(row["skill_id"])
            notifications.append(
                {
                    "kind": "completed",
                    "title": row["skill_name"],
                    "message": "Course completed successfully.",
                    "created_at": row["recorded_at"],
                }
            )

    for row in video_rows:
        notifications.append(
            {
                "kind": "video",
                "title": row["skill_name"],
                "message": f"Completed video: {row['title']}",
                "created_at": row["completed_at"],
            }
        )

    notifications.sort(key=lambda item: item["created_at"], reverse=True)
    return notifications[:limit]


@app.context_processor
def inject_user():
    user = get_current_user()
    notification_count = 0
    if user is not None:
        notification_count = len(get_notifications(user["id"], limit=20))
    return {
        "current_user": user,
        "notifications_count": notification_count,
    }


@app.route("/")
def index():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = normalize_text(request.form.get("username", ""))
        email = normalize_text(request.form.get("email", "")).lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not email or not password or not confirm_password:
            flash("All signup fields are required.", "error")
            return render_template("signup.html")
        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("signup.html")
        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
            return render_template("signup.html")

        db = get_db()
        existing_user = db.execute(
            "SELECT id FROM users WHERE username = ? OR email = ?",
            (username, email),
        ).fetchone()
        if existing_user:
            flash("Username or email already exists.", "error")
            return render_template("signup.html")

        password_hash = generate_password_hash(password)
        db.execute(
            """
            INSERT INTO users (username, email, password_hash)
            VALUES (?, ?, ?)
            """,
            (username, email, password_hash),
        )
        db.commit()
        flash("Account created successfully. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("signup.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        identity = normalize_text(request.form.get("identity", ""))
        password = request.form.get("password", "")

        if not identity or not password:
            flash("Username/email and password are required.", "error")
            return render_template("login.html")

        db = get_db()
        user = db.execute(
            """
            SELECT id, username, email, password_hash
            FROM users
            WHERE username = ? OR email = ?
            """,
            (identity, identity.lower()),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid login credentials.", "error")
            return render_template("login.html")

        session.clear()
        session["user_id"] = user["id"]
        flash(f"Welcome back, {user['username']}.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    data = build_dashboard_data(session["user_id"])
    return render_template(
        "dashboard.html",
        skills=data["skills"],
        stats=data["stats"],
        active_page="dashboard",
    )


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile_page():
    if request.method == "POST":
        db = get_db()
        db.execute(
            """
            UPDATE users
            SET
                phone_number = ?,
                department = ?,
                college_name = ?,
                year_of_study = ?,
                birth_date = ?,
                github_link = ?,
                leetcode_link = ?
            WHERE id = ?
            """,
            (
                normalize_text(request.form.get("phone_number", "")),
                normalize_text(request.form.get("department", "")),
                normalize_text(request.form.get("college_name", "")),
                normalize_text(request.form.get("year_of_study", "")),
                request.form.get("birth_date", "").strip(),
                normalize_text(request.form.get("github_link", "")),
                normalize_text(request.form.get("leetcode_link", "")),
                session["user_id"],
            ),
        )
        db.commit()
        return redirect(url_for("dashboard"))

    data = build_dashboard_data(session["user_id"])
    return render_template(
        "profile.html",
        stats=data["stats"],
        recent_notifications=get_notifications(session["user_id"], limit=5),
        active_page="profile",
        profile_status=request.args.get("status", ""),
    )


@app.route("/add-skill-page")
@login_required
def add_skill_page():
    data = build_dashboard_data(session["user_id"])
    return render_template(
        "add_skill_page.html",
        skills=data["skills"],
        stats=data["stats"],
        active_page="add-skill",
    )


@app.route("/materials")
@login_required
def materials_page():
    data = build_dashboard_data(session["user_id"])
    return render_template(
        "materials.html",
        skills=data["skills"],
        stats=data["stats"],
        active_page="materials",
    )


@app.route("/analytics")
@login_required
def analytics_page():
    data = build_dashboard_data(session["user_id"])
    return render_template(
        "analytics.html",
        stats=data["stats"],
        category_labels=json.dumps(data["category_labels"]),
        category_counts=json.dumps(data["category_counts"]),
        history_labels=json.dumps(data["history_labels"]),
        history_values=json.dumps(data["history_values"]),
        video_history_labels=json.dumps(data["video_history_labels"]),
        video_history_values=json.dumps(data["video_history_values"]),
        course_compare_labels=json.dumps(data["course_compare_labels"]),
        course_compare_values=json.dumps(data["course_compare_values"]),
        active_page="analytics",
    )


@app.route("/notifications")
@login_required
def notifications_page():
    return render_template(
        "notifications.html",
        notifications=get_notifications(session["user_id"]),
        active_page="notifications",
    )


@app.route("/track-videos")
@login_required
def track_videos_page():
    data = build_dashboard_data(session["user_id"])
    return render_template(
        "track_videos.html",
        skills=data["skills"],
        stats=data["stats"],
        active_page="track-videos",
    )


@app.route("/skills/<int:skill_id>")
@login_required
def skill_detail(skill_id):
    skill = get_skill_for_user(skill_id, session["user_id"])
    if skill is None:
        flash("Skill not found.", "error")
        return redirect(url_for("dashboard"))
    if skill["source_type"] != "playlist":
        flash("Only playlist skills have a dedicated tracking page.", "warning")
        return redirect(url_for("dashboard"))

    chart_data = get_skill_chart_data(skill_id)
    return render_template(
        "playlist_detail.html",
        skill=dict(skill),
        videos=get_playlist_videos(skill_id),
        progress_labels=json.dumps(chart_data["progress_labels"]),
        progress_values=json.dumps(chart_data["progress_values"]),
        completion_labels=json.dumps(chart_data["completion_labels"]),
        completion_values=json.dumps(chart_data["completion_values"]),
        active_page="track-videos",
    )


@app.route("/add_skill", methods=["POST"])
@login_required
def add_skill():
    skill_name = normalize_text(request.form.get("skill_name", ""))
    category = normalize_text(request.form.get("category", ""))
    playlist_url = normalize_text(request.form.get("playlist_url", ""))
    progress = parse_progress(request.form.get("progress"))

    if not category:
        flash("Category is required.", "error")
        return redirect(url_for("dashboard"))

    db = get_db()
    now = utc_now()

    if playlist_url:
        try:
            playlist = extract_playlist_details(playlist_url)
        except (ValueError, RuntimeError) as exc:
            flash(str(exc), "error")
            return redirect_back("add_skill_page")

        if not skill_name:
            skill_name = playlist["title"]

        cursor = db.execute(
            """
            INSERT INTO skills (
                user_id, skill_name, category, progress, created_at, updated_at,
                source_type, source_url, total_items, completed_items
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session["user_id"],
                skill_name,
                category,
                0,
                now,
                now,
                "playlist",
                playlist["playlist_url"],
                len(playlist["entries"]),
                0,
            ),
        )
        skill_id = cursor.lastrowid

        for entry in playlist["entries"]:
            db.execute(
                """
                INSERT INTO playlist_videos (
                    skill_id, youtube_video_id, title, video_url, video_index, completed_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    skill_id,
                    entry["youtube_video_id"],
                    entry["title"],
                    entry["video_url"],
                    entry["video_index"],
                    None,
                    now,
                ),
            )

        db.execute(
            """
            INSERT INTO progress_history (skill_id, progress, recorded_at)
            VALUES (?, ?, ?)
            """,
            (skill_id, 0, now),
        )
        db.commit()
        flash("Playlist imported and ready for tracking.", "success")
        return redirect_back("add_skill_page")

    if not skill_name or progress is None:
        flash("Skill name and valid progress are required for manual tracking.", "error")
        return redirect_back("add_skill_page")

    cursor = db.execute(
        """
        INSERT INTO skills (
            user_id, skill_name, category, progress, created_at, updated_at,
            source_type, source_url, total_items, completed_items
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session["user_id"],
            skill_name,
            category,
            progress,
            now,
            now,
            "manual",
            None,
            0,
            0,
        ),
    )
    db.execute(
        """
        INSERT INTO progress_history (skill_id, progress, recorded_at)
        VALUES (?, ?, ?)
        """,
        (cursor.lastrowid, progress, now),
    )
    db.commit()
    flash("Skill added successfully.", "success")
    return redirect_back("add_skill_page")


@app.route("/update_skill", methods=["POST"])
@login_required
def update_skill():
    skill_id = request.form.get("skill_id")
    skill_name = normalize_text(request.form.get("skill_name", ""))
    category = normalize_text(request.form.get("category", ""))
    progress = parse_progress(request.form.get("progress"))

    if not skill_id or not skill_name or not category:
        flash("All skill fields are required.", "error")
        return redirect_back("track_videos_page")

    db = get_db()
    skill = db.execute(
        """
        SELECT id, user_id, source_type
        FROM skills
        WHERE id = ? AND user_id = ?
        """,
        (skill_id, session["user_id"]),
    ).fetchone()
    if skill is None:
        flash("Skill not found.", "error")
        return redirect_back("track_videos_page")

    now = utc_now()
    if skill["source_type"] == "playlist":
        db.execute(
            """
            UPDATE skills
            SET skill_name = ?, category = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (skill_name, category, now, skill_id, session["user_id"]),
        )
        db.commit()
        flash("Playlist skill details updated.", "success")
        return redirect_back("track_videos_page")

    if progress is None:
        flash("Manual skills require a valid progress value.", "error")
        return redirect_back("track_videos_page")

    db.execute(
        """
        UPDATE skills
        SET skill_name = ?, category = ?, progress = ?, updated_at = ?
        WHERE id = ? AND user_id = ?
        """,
        (skill_name, category, progress, now, skill_id, session["user_id"]),
    )
    db.execute(
        """
        INSERT INTO progress_history (skill_id, progress, recorded_at)
        VALUES (?, ?, ?)
        """,
        (skill_id, progress, now),
    )
    db.commit()
    flash("Skill updated successfully.", "success")
    return redirect_back("track_videos_page")


@app.route("/toggle_video_completion", methods=["POST"])
@login_required
def toggle_video_completion():
    skill_id = request.form.get("skill_id")
    video_id = request.form.get("video_id")
    next_url = request.form.get("next_url")

    if not skill_id or not video_id:
        flash("Video tracking data is missing.", "error")
        return redirect_back("track_videos_page")

    db = get_db()
    video = db.execute(
        """
        SELECT pv.id, pv.completed_at, pv.skill_id, pv.title, s.skill_name
        FROM playlist_videos pv
        JOIN skills s ON s.id = pv.skill_id
        WHERE pv.id = ? AND pv.skill_id = ? AND s.user_id = ?
        """,
        (video_id, skill_id, session["user_id"]),
    ).fetchone()

    if video is None:
        flash("Video not found.", "error")
        return redirect_back("track_videos_page")

    completed_at = None if video["completed_at"] else utc_now()
    db.execute(
        """
        UPDATE playlist_videos
        SET completed_at = ?
        WHERE id = ? AND skill_id = ?
        """,
        (completed_at, video_id, skill_id),
    )
    db.commit()
    recalculate_skill_progress(skill_id)
    flash("Video progress updated.", "success")
    return redirect_back("track_videos_page")


@app.route("/delete_skill", methods=["POST"])
@login_required
def delete_skill():
    skill_id = request.form.get("skill_id")
    if not skill_id:
        flash("Skill ID is required.", "error")
        return redirect_back("track_videos_page")

    db = get_db()
    skill = db.execute(
        "SELECT id FROM skills WHERE id = ? AND user_id = ?",
        (skill_id, session["user_id"]),
    ).fetchone()
    if skill is None:
        flash("Skill not found.", "error")
        return redirect_back("track_videos_page")

    db.execute("DELETE FROM progress_history WHERE skill_id = ?", (skill_id,))
    db.execute("DELETE FROM playlist_videos WHERE skill_id = ?", (skill_id,))
    db.execute(
        "DELETE FROM skills WHERE id = ? AND user_id = ?",
        (skill_id, session["user_id"]),
    )
    db.commit()
    flash("Skill deleted successfully.", "success")
    return redirect_back("track_videos_page")


@app.errorhandler(404)
def not_found(_error):
    return render_template("404.html"), 404


@app.errorhandler(500)
def internal_error(_error):
    return render_template("500.html"), 500


@app.before_request
def initialize_database():
    init_db()
import os

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
