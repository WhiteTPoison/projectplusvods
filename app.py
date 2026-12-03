import os
import secrets
from pathlib import Path

from flask import Flask, render_template, request , redirect
from markupsafe import escape
from urllib.parse import urlparse
from flask_paginate import Pagination, get_page_parameter
from utils.update_template import get_recent_events, get_last_updated_date

import admin
import db
from models import Channel


def load_secret_key():
    """Signs the session cookie. FLASK_SECRET_KEY if set, else the flask_secret_key file (created on first run)."""
    if os.environ.get('FLASK_SECRET_KEY'):
        return os.environ['FLASK_SECRET_KEY']
    path = Path('flask_secret_key')
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()


app = Flask(__name__)
app.secret_key = load_secret_key()
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
db.init_app(app)
app.register_blueprint(admin.bp)


# This injects recent events and last updated date into the template context for all routes
# If we see performance issues with db queries we can refactor with a cache or something
@app.context_processor
def inject_globals():
    return {
        "recent_events": get_recent_events(),
        "last_updated": get_last_updated_date(),
    }

def get_channels():
    channels = []
    with open('data/channel_ids.txt') as f:
        for line in f.readlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            url, rest = line.split(': ')
            _, name = rest.split(' ')[0], rest.split(' ')[1:]
            name = ' '.join(name)
            channels.append(Channel(url=url, name=name))
    return channels

def validate_submission_input(url, p1_char, p2_char, p1_tag, p2_tag, event, round, date):
    if not url:
        return "Need a URL."
    if len(url) <= 0:
        return "URL must be non-empty."
    netloc = urlparse(url).netloc
    if netloc.replace('www.', '') not in ['youtube.com', 'twitch.tv']:
        return "Only YouTube and Twitch VODs are accepted for now."
    return None

# @app.route("/")
# def home_page():
    #We are redirecting to search page because search is basically the same as home page now

    # latest_vods = list(db.latest_vods())
    # patches = db.load_patches()
    # vods = db.patch_vods(latest_vods, patches)

    # # pagination setup

    # page = request.args.get(get_page_parameter(), type=int, default=1)
    # # number of items per page
    # per_page = 80
    # offset = (page - 1) * per_page
    # total = len(vods)

    # # slice vods for current page
    # vods_paginated = vods[offset: offset + per_page]
    # pagination = Pagination(
    #     page=page,
    #     per_page=per_page,
    #     total=total,
    #     inner_window=2,
    #     outer_window=1,
    #     prev_label='<&nbsp;&nbsp;&nbsp;Previous',
    #     next_label='Next&nbsp;&nbsp;&nbsp;>',
    #     css_framework='bootstrap5',
    #     bs_version=5
    # )

    # return render_template(
    #     "home.jinja2",
    #     vods=vods_paginated,        is_search=False,
    #     pagination=pagination
    # )
    # return redirect("/search", code=302)
def search_args():
    """The search form's values from the query string: (p1, p2, c1, c2, event, patch)."""
    p1 = request.args.get('p1') or ''
    p2 = request.args.get('p2') or ''
    c1 = request.args.get('c1')
    if not c1 or c1.lower() == 'any':
        c1 = ''
    c2 = request.args.get('c2')
    if not c2 or c2.lower() == 'any':
        c2 = ''
    event = request.args.get('event') or ''
    # Any number of patch= values: patch names, or 'P+' / 'PM' for every patch of that game.
    patch = [p for p in request.args.getlist('patch') if p and p.lower() != 'any']
    return p1, p2, c1, c2, event, patch

@app.route("/")
def search_page():
    p1, p2, c1, c2, event, patch = search_args()
    search_results = list(db.search_vods(p1, p2, c1, c2, event))
    patches = db.load_patches()
    vods = db.patch_vods(search_results, patches)
    return render_search_results(vods, patches)

@app.route("/doubles")
def doubles_page():
    p1, p2, c1, c2, event, patch = search_args()
    patches = db.load_patches()
    vods = db.patch_doubles(db.search_doubles(p1, p2, c1, c2, event), patches)
    return render_search_results(vods, patches)

def render_search_results(vods, patches):
    """The search page (singles or doubles) for already patched search results."""
    p1, p2, c1, c2, event, patch = search_args()

    # Patches are assigned by date after the query, so the patch filter is applied here.
    # A VOD is kept if its patch matches any selected value.
    if patch:
        def patch_selected(name):
            return name and any(name.startswith(p + ' ') if p in ('P+', 'PM') else name == p for p in patch)
        vods = [v for v in vods if patch_selected(v.patch_name)]

    #pagination

    page = request.args.get(get_page_parameter(), type=int, default=1)
    per_page = 80
    offset = (page - 1) * per_page
    total = len(vods)

    # slice vods for current page
    vods = vods[offset: offset + per_page]
    pagination = Pagination(
        page=page,
        per_page=per_page,
        total=total,
        inner_window=2,
        outer_window=1,
        prev_label='<&nbsp;&nbsp;&nbsp;Previous',
        next_label='Next&nbsp;&nbsp;&nbsp;>',
        css_framework='bootstrap5',
        bs_version=5,
        display_msg="{start} - {end} / {total}"
    )
    
    return render_template(
        "home.jinja2",
        vods=vods,
        c1=c1,
        c2=c2,
        p1=p1,
        p2=p2,
        event=event,
        patch=patch,
        patch_names=[p.name for p in patches],
        channels=get_channels(),
        is_search=True,
        pagination=pagination,
        )

@app.post("/submission")
def vod_post():
    url = escape(request.form['url']) if 'url' in request.form else None
    p1_char = escape(request.form['p1_char']) if 'p1_char' in request.form else None
    if p1_char == 'none':
        p1_char = None
    p1_tag = escape(request.form['p1_tag']) if 'p1_tag' in request.form else None
    p2_char = escape(request.form['p2_char']) if 'p2_char' in request.form else None
    if p2_char == 'none':
        p2_char = None
    p2_tag = escape(request.form['p2_tag']) if 'p2_tag' in request.form else None
    event = escape(request.form['event']) if 'event' in request.form else None
    round = escape(request.form['round']) if 'round' in request.form else None
    date = escape(request.form['date']) if 'date' in request.form else None

    error = validate_submission_input(url, p1_char, p2_char, p1_tag, p2_tag, event, round, date)
    if not error:
        db.create_submission(url, p1_char, p2_char, p1_tag, p2_tag, event, round, date)
        return render_template('submission_success.jinja2')
    return render_template('submission_fail.jinja2')

@app.route("/submit")
def submit_page():
    return render_template("home.jinja2")

@app.route("/credits")
def credits_page():
    return render_template(
        "home.jinja2",
        channels=get_channels(),
        )

@app.route("/contact")
def contact_page():
    return render_template("home.jinja2")

@app.route("/about")
def about_page():
    return render_template("home.jinja2")

@app.route("/resources")
def resources_page():
    return render_template("home.jinja2")