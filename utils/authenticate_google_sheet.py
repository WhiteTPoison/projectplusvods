import click
import gspread

from google.oauth2.service_account import Credentials
from gspread.worksheet import Worksheet

# These values should be replaced with your actual Google Sheet ID and worksheet name

SHEET_ID = '1kKvNCndcfb4ePEtqtyjCbqHNPnTq1kxkUaZtPF1YOAM'
WORKSHEET_NAME = 'vods'
# Doubles sets, in a second worksheet of the same spreadsheet. Optional: without it, doubles are skipped.
DOUBLES_WORKSHEET_NAME = 'doubles'
DOUBLES_HEADER = [
    'URL',
    'Team 1 Player 1', 'Characters (Optional)', 'Team 1 Player 2', 'Characters (Optional)',
    'Team 2 Player 1', 'Characters (Optional)', 'Team 2 Player 2', 'Characters (Optional)',
    'Event Name', 'Round (Optional)', 'Date (YYYY-MM-DD)',
]

SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    # Read-only access to the sheet's sharing settings, to check who can edit it (see sheet_editor_emails).
    'https://www.googleapis.com/auth/drive.metadata.readonly',
]

# Google Drive roles that can edit a file.
WRITE_ROLES = {'owner', 'organizer', 'fileOrganizer', 'writer'}


def get_client() -> gspread.Client:
    credentials = Credentials.from_service_account_file(
        'google_service_account.json',
        scopes=SCOPES,
    )
    return gspread.authorize(credentials)


def get_vods_sheet() -> Worksheet | None:

    click.echo('Authenticating with Google Sheets...')

    try:
        client = get_client()
        click.echo('Google Sheets authentication successful.')
        click.echo('Obtained sheet successfully.')
        return client.open_by_key(SHEET_ID).worksheet(WORKSHEET_NAME)

    except Exception as e:
        click.echo(f'Google Sheets error: {e}')
        return None


def get_doubles_sheet() -> Worksheet | None:
    """The doubles worksheet, or None if the spreadsheet doesn't have one. Raises on other errors."""
    try:
        return get_client().open_by_key(SHEET_ID).worksheet(DOUBLES_WORKSHEET_NAME)
    except gspread.exceptions.WorksheetNotFound:
        return None


def sheet_editor_emails() -> set[str]:
    """Lowercased emails of the Google accounts the VODs sheet is shared with as editors (or owner).

    Only accounts added by email count. Edit access through a Google Group, a whole domain or
    "anyone with the link" is not included. Needs the Google Drive API enabled in the service
    account's Google Cloud project. Raises on API errors.
    """
    permissions = get_client().list_permissions(SHEET_ID)
    return {
        p['emailAddress'].lower()
        for p in permissions
        if p.get('type') == 'user'
        and p.get('role') in WRITE_ROLES
        and p.get('emailAddress')
        and not p.get('deleted')
    }
