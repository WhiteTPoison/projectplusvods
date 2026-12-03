"""Admin sign-in (Google) and the admin page.

Anyone can sign in with Google, but only accounts the VODs Google Sheet is shared with as an
editor get admin status. The Google sign-in only asks for the user's email address; the sheet's
sharing list is read with the service account (see utils/authenticate_google_sheet.py).
"""
import hmac
import os
import secrets
from urllib.parse import urlparse

import google.auth.transport.requests
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from google.oauth2 import id_token
from google_auth_oauthlib.flow import Flow

import db
from utils.authenticate_google_sheet import sheet_editor_emails

# OAuth client of type "Web application", downloaded from the Google Cloud console.
OAUTH_CLIENT_FILE = 'google_oauth_client.json'
LOGIN_SCOPES = ['openid', 'https://www.googleapis.com/auth/userinfo.email']

# Google may report the granted scopes in a different form than requested; that isn't an error.
os.environ.setdefault('OAUTHLIB_RELAX_TOKEN_SCOPE', '1')

bp = Blueprint('admin', __name__)


def _flow(**kwargs):
    redirect_uri = url_for('admin.auth_callback', _external=True)
    if urlparse(redirect_uri).hostname in ('localhost', '127.0.0.1'):
        # oauthlib refuses plain http. Allow it only for local development.
        os.environ['OAUTHLIB_INSECURE_TRANSPORT'] = '1'
    return Flow.from_client_secrets_file(OAUTH_CLIENT_FILE, scopes=LOGIN_SCOPES, redirect_uri=redirect_uri, **kwargs)


def csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_urlsafe(32)
    return session['csrf_token']


def check_csrf():
    expected = session.get('csrf_token')
    if not expected or not hmac.compare_digest(request.form.get('csrf_token', ''), expected):
        abort(400)


@bp.app_context_processor
def inject_admin_globals():
    return {'csrf_token': csrf_token}


def can_edit_sheet(email):
    """True if the account has edit access to the VODs sheet. Raises if the sheet's sharing can't be read."""
    return email.lower() in sheet_editor_emails()


@bp.route('/login')
def login():
    if not os.path.exists(OAUTH_CLIENT_FILE):
        flash('Google sign-in is not set up on this server.', 'error')
        return redirect(url_for('admin.admin_page'))

    flow = _flow()
    auth_url, state = flow.authorization_url(prompt='select_account', access_type='online')
    session['oauth_state'] = state
    session['oauth_code_verifier'] = flow.code_verifier
    return redirect(auth_url)


@bp.route('/auth/callback')
def auth_callback():
    state = session.pop('oauth_state', None)
    code_verifier = session.pop('oauth_code_verifier', None)
    if request.args.get('error') or not state:
        flash('Sign-in was cancelled.', 'error')
        return redirect(url_for('admin.admin_page'))

    try:
        flow = _flow(state=state, code_verifier=code_verifier)
        flow.fetch_token(authorization_response=request.url)
        info = id_token.verify_oauth2_token(
            flow.credentials.id_token,
            google.auth.transport.requests.Request(),
            flow.client_config['client_id'],
        )
    except Exception:
        current_app.logger.exception('Google sign-in failed')
        flash('Google sign-in failed. Please try again.', 'error')
        return redirect(url_for('admin.admin_page'))

    email = info.get('email')
    if not email or not info.get('email_verified'):
        flash('Your Google account has no verified email address.', 'error')
        return redirect(url_for('admin.admin_page'))

    try:
        is_admin = can_edit_sheet(email)
    except Exception:
        current_app.logger.exception('Could not read the VODs sheet permissions')
        flash('Signed in, but the site could not check your access to the VODs sheet. Please try again later.', 'error')
        is_admin = False

    # New session on sign-in, so nothing from before the sign-in carries over.
    session.clear()
    session['email'] = email
    session['is_admin'] = is_admin
    return redirect(url_for('admin.admin_page'))


@bp.route('/logout')
def logout():
    session.clear()
    return redirect('/')


@bp.route('/admin')
def admin_page():
    vod_count = doubles_count = None
    if session.get('is_admin'):
        vod_count = db.get_db().execute('SELECT COUNT(*) FROM vod;').fetchone()[0]
        doubles_count = db.get_db().execute('SELECT COUNT(*) FROM doubles_vod;').fetchone()[0]
    return render_template('home.jinja2', vod_count=vod_count, doubles_count=doubles_count)


@bp.post('/admin/refresh')
def refresh_vods():
    check_csrf()
    email = session.get('email')
    if not email or not session.get('is_admin'):
        abort(403)

    # Check again, in case the account's edit access to the sheet was removed since it signed in.
    try:
        allowed = can_edit_sheet(email)
    except Exception:
        current_app.logger.exception('Could not read the VODs sheet permissions')
        flash('Could not check your access to the VODs sheet. Please try again later.', 'error')
        return redirect(url_for('admin.admin_page'))
    if not allowed:
        session['is_admin'] = False
        flash('Your account no longer has edit access to the VODs sheet.', 'error')
        return redirect(url_for('admin.admin_page'))

    replace = request.form.get('mode') == 'rebuild'
    try:
        result = db.ingest_sheet(replace=replace)
    except Exception as e:
        current_app.logger.exception('VOD refresh failed')
        flash(f'Refresh failed, the VODs tables were not changed: {e}', 'error')
        return redirect(url_for('admin.admin_page'))

    current_app.logger.info('%s refreshed the VODs tables (replace=%s): %d VODs and %d doubles VODs added',
                            email, replace, result.vods, result.doubles)

    def count(n, noun):
        return f'{n} {noun}{"" if n == 1 else "s"}'

    if replace:
        message = f'Rebuilt the VODs table from the sheet: {count(result.vods, "VOD")}.'
        if result.has_doubles_sheet:
            message += f' Rebuilt the doubles table: {count(result.doubles, "VOD")}.'
    else:
        message = f'Added {count(result.vods, "new VOD")}'
        message += f' and {count(result.doubles, "new doubles VOD")} from the sheet.' if result.has_doubles_sheet else ' from the sheet.'
    if not result.has_doubles_sheet:
        message += ' The sheet has no "doubles" worksheet, so doubles were not changed.'
    if result.malformed:
        message += f' Skipped {count(len(result.malformed), "malformed row")}.'
    if result.doubles_malformed:
        message += f' Skipped {count(len(result.doubles_malformed), "doubles row")} missing a URL, player or event.'
    flash(message, 'success')
    return redirect(url_for('admin.admin_page'))
