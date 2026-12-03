import sqlite3
import click
import re
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from flask import current_app, g
from utils.authenticate_google_sheet import get_vods_sheet, get_doubles_sheet

from models import Vod, Patch, VodAndPatch, ParsedVodTitle, DoublesVod

CHAR_NAME_TO_ID = {
    "random": 1,
    "bowser": 2,
    "captain falcon": 3,
    "charizard": 4,
    "diddy kong": 5,
    "donkey kong": 6,
    "falco": 7,
    "fox": 8,
    "ganondorf": 9,
    "ice climbers": 10,
    "ike": 11,
    "ivysaur": 12,
    "jigglypuff": 13,
    "king dedede": 14,
    "kirby": 15,
    "knuckles": 16,
    "link": 17,
    "lucario": 18,
    "lucas": 19,
    "luigi": 20,
    "mario": 21,
    "marth": 22,
    "meta knight": 23,
    "mewtwo": 24,
    "mr. game & watch": 25,
    "ness": 26,
    "olimar": 27,
    "peach": 28,
    "pikachu": 29,
    "pit": 30,
    "r.o.b.": 31,
    "roy": 32,
    "samus": 33,
    "sheik": 34,
    "snake": 35,
    "sonic": 36,
    "squirtle": 37,
    "toon link": 38,
    "wario": 39,
    "wolf": 40,
    "yoshi": 41,
    "zelda": 42,
    "zero suit samus": 43
}

# STATUS VALUES

NOT_REVIEWED_STATUS = 1
REJECTED_STATUS = 2
APPROVED_STATUS = 3

# GAME VALUES

PROJECT_PLUS = 1

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(
           'database.db',
            detect_types=sqlite3.PARSE_DECLTYPES
        )
        g.db.row_factory = sqlite3.Row

    return g.db


def close_db(e=None):
    db = g.pop('db', None)

    if db is not None:
        db.close()

def init_db():
    db = get_db()

    with current_app.open_resource('schema.sql') as f:
        db.executescript(f.read().decode('utf8'))
    ensure_doubles_table()

# Doubles sets, from the sheet's "doubles" worksheet. Team 1 is p1 + p2, team 2 is p3 + p4.
# cN_ids: the characters player N used, as comma-separated game_character IDs in the order listed
# ("8" or "8,22"); NULL when they aren't known.
# Created here rather than only in schema.sql so existing databases get the table without init-db.
DOUBLES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS doubles_vod (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game_id INTEGER NOT NULL,
  event_id INTEGER NOT NULL,
  url TEXT NOT NULL,
  p1_id INTEGER NOT NULL,
  c1_ids TEXT,
  p2_id INTEGER NOT NULL,
  c2_ids TEXT,
  p3_id INTEGER NOT NULL,
  c3_ids TEXT,
  p4_id INTEGER NOT NULL,
  c4_ids TEXT,
  vod_date TIMESTAMP,
  round TEXT,
  FOREIGN KEY (game_id) REFERENCES game (id),
  FOREIGN KEY (event_id) REFERENCES event (id),
  FOREIGN KEY (p1_id) REFERENCES player (id),
  FOREIGN KEY (p2_id) REFERENCES player (id),
  FOREIGN KEY (p3_id) REFERENCES player (id),
  FOREIGN KEY (p4_id) REFERENCES player (id)
);
CREATE INDEX IF NOT EXISTS idx_doubles_vod_url ON doubles_vod (url);
"""

def ensure_doubles_table():
    db = get_db()
    db.executescript(DOUBLES_TABLE_SQL)
    db.commit()

# Common nicknames, abbreviations and misspellings, mapped to canonical names.
CHAR_ALIASES = {
    "falcon": "captain falcon", "c. falcon": "captain falcon", "c.falcon": "captain falcon",
    "c falcon": "captain falcon", "cf": "captain falcon", "capt. falcon": "captain falcon",
    "dedede": "king dedede", "d3": "king dedede", "ddd": "king dedede", "king d3": "king dedede",
    "diddy": "diddy kong", "dk": "donkey kong",
    "ganon": "ganondorf", "ganondorfdorf": "ganondorf",
    "ics": "ice climbers", "ic": "ice climbers", "icies": "ice climbers", "icys": "ice climbers", "ice climber": "ice climbers",
    "ivy": "ivysaur",
    "puff": "jigglypuff", "jiggs": "jigglypuff", "jigglypuf": "jigglypuff",
    "knux": "knuckles",
    "mk": "meta knight", "metaknight": "meta knight",
    "m2": "mewtwo", "mew2": "mewtwo",
    "g&w": "mr. game & watch", "gnw": "mr. game & watch", "gw": "mr. game & watch", "g & w": "mr. game & watch",
    "game & watch": "mr. game & watch", "game and watch": "mr. game & watch", "mr game & watch": "mr. game & watch",
    "mr. game and watch": "mr. game & watch", "mr game and watch": "mr. game & watch", "mr. g&w": "mr. game & watch",
    "oli": "olimar", "olimar & alph": "olimar", "alph": "olimar",
    "pika": "pikachu",
    "rob": "r.o.b.", "r.o.b": "r.o.b.",
    "shiek": "sheik",
    "solid snake": "snake",
    "squirt": "squirtle",
    "tink": "toon link", "tl": "toon link", "toonlink": "toon link", "t.link": "toon link",
    "zss": "zero suit samus", "zero suit": "zero suit samus", "zerosuit samus": "zero suit samus",
    "zard": "charizard",
    "rand": "random",
}

def get_character_ids(name):
    """All character IDs in a cell like "Falco, Fox" or "Falco/Fox", in order, without duplicates.
    Unknown names are skipped. ("Mr. Game & Watch" is one character, so '&' is not a separator.)"""
    ids = []
    for part in re.split(r'[,/]', name or ''):
        part = part.strip().lower()
        char_id = CHAR_NAME_TO_ID.get(CHAR_ALIASES.get(part, part))
        if char_id and char_id not in ids:
            ids.append(char_id)
    return ids

def get_character_id(name):
    # When multiple characters are listed (e.g. "Falco, Mario" or "Falco/Mario"), use the first one.
    ids = get_character_ids(name)
    return ids[0] if ids else None

def split_characters(name):
    """(first character ID, the other IDs as "7,21" or None) for storing in vod.cN_id / vod.cN_extra_ids."""
    ids = get_character_ids(name)
    if not ids:
        return None, None
    return ids[0], ','.join(str(i) for i in ids[1:]) or None

def parse_extra_ids(extra_ids):
    return [int(i) for i in extra_ids.split(',') if i] if extra_ids else []

def character_map():
    """{character id: (name, icon_url)} for every character."""
    rows = get_db().cursor().execute("SELECT id, name, icon_url FROM game_character;").fetchall()
    return {id: (name, icon_url) for id, name, icon_url in rows}

def characters_for(chars, first_id, extra_ids):
    """[(name, icon_url), ...] for one side of a vod."""
    return [chars[i] for i in [first_id] + parse_extra_ids(extra_ids) if i in chars]

def ensure_event(event):
    """Creates a new Event entry if it doesn't already exist and returns the ID."""
    db = get_db()
    entry = db.cursor().execute("SELECT id, name FROM event WHERE name = ?;", (event,)).fetchone()
    if not entry:
        db.cursor().execute("INSERT INTO event (name) VALUES (?);", (event,))
        entry = db.cursor().execute("SELECT id, name FROM event WHERE name = ?;", (event,)).fetchone()
    
    return entry[0] if entry else None

def ensure_player(player):
    """Creates a new Player entry if it doesn't already exist and returns the ID."""
    db = get_db()
    entry = db.cursor().execute("SELECT id, tag FROM player WHERE tag = ?;", (player,)).fetchone()
    if not entry:
        db.cursor().execute("INSERT INTO player (tag) VALUES (?);", (player,))
        entry = db.cursor().execute("SELECT id, tag FROM player WHERE tag = ?;", (player,)).fetchone()
    
    return entry[0] if entry else None

def create_submission(url, p1_char, p2_char, p1_tag, p2_tag, event, round, date):
    db = get_db()
    db.cursor().execute("""
    INSERT INTO submission (game_id, url, status, p1, c1, p2, c2, event, round, date)
    VALUES                 (?,       ?,   ?,      ?,  ?,  ?,  ?,  ?,     ?,     ?);
    """,
    (PROJECT_PLUS, url, NOT_REVIEWED_STATUS, p1_tag, p1_char, p2_tag, p2_char, event, round, date,))
    db.commit()

def vod_exists(url):
    db = get_db()
    existing_vod = db.cursor().execute("SELECT id from vod WHERE url = ? LIMIT 1;", (url,)).fetchone()
    return True if existing_vod else False

def latest_vods(amount=10000):
    db = get_db()
    vods = db.cursor().execute("""
    SELECT vod.id, vod.url, p1.tag, p2.tag, vod.c1_id, vod.c1_extra_ids, vod.c2_id, vod.c2_extra_ids, e.name, vod.round, vod.vod_date
    FROM vod
        INNER JOIN event e ON e.id = vod.event_id
        INNER JOIN player p1 ON p1.id = vod.p1_id
        INNER JOIN player p2 ON p2.id = vod.p2_id
        INNER JOIN game_character c1 ON c1.id = vod.c1_id
        INNER JOIN game_character c2 ON c2.id = vod.c2_id
    ORDER BY vod_date DESC
    LIMIT ?
    """, (amount,)).fetchall()

    chars = character_map()
    result = []
    for id, url, p1_tag, p2_tag, c1_id, c1_extra, c2_id, c2_extra, event, round, vod_date in vods:
        result.append(Vod(
            url=url,
            round=round,
            p1_tag=p1_tag,
            p2_tag=p2_tag,
            c1_chars=characters_for(chars, c1_id, c1_extra),
            c2_chars=characters_for(chars, c2_id, c2_extra),
            vod_date=vod_date,
            event_name=event
        ))
    return result

def search_vods(p1, p2, c1, c2, event, amount=-1):  # -1 = no LIMIT in SQLite
    """c1/c2 are lowercase character names ('' for any). A player matches a character if it is any of
    the characters they played; with both set, the two must be on opposite sides."""
    db = get_db()

    p1_match = '%' + p1 + '%'
    p2_match = '%' + p2 + '%'
    event_match = '%' + event + '%'

    c1_id = get_character_id(c1) if c1 else None
    c2_id = get_character_id(c2) if c2 else None
    if (c1 and not c1_id) or (c2 and not c2_id):
        return []  # Unknown character name.

    def side_has(side, char_id):
        if not char_id:
            return '1', []
        return (f"(vod.c{side}_id = ? OR (',' || IFNULL(vod.c{side}_extra_ids, '') || ',') LIKE ?)",
                [char_id, f'%,{char_id},%'])

    a1, a1_params = side_has(1, c1_id)
    b2, b2_params = side_has(2, c2_id)
    a2, a2_params = side_has(2, c1_id)
    b1, b1_params = side_has(1, c2_id)

    vods = db.cursor().execute(f"""
    SELECT vod.id, vod.url, p1.tag, p2.tag, vod.c1_id, vod.c1_extra_ids, vod.c2_id, vod.c2_extra_ids, e.name, vod.round, vod.vod_date
    FROM vod
        INNER JOIN event e ON e.id = vod.event_id
        INNER JOIN player p1 ON p1.id = vod.p1_id
        INNER JOIN player p2 ON p2.id = vod.p2_id
        INNER JOIN game_character c1 ON c1.id = vod.c1_id
        INNER JOIN game_character c2 ON c2.id = vod.c2_id
    WHERE
        (p1.tag LIKE ? OR p2.tag LIKE ?)
        AND (p1.tag LIKE ? OR p2.tag LIKE ?)
        AND (({a1} AND {b2}) OR ({a2} AND {b1}))
        AND (e.name LIKE ?)
    ORDER BY vod_date DESC
    LIMIT ?;
    """, [p1_match, p1_match, p2_match, p2_match] + a1_params + b2_params + a2_params + b1_params
         + [event_match, amount]).fetchall()

    chars = character_map()
    result = []
    for id, url, p1_tag, p2_tag, vc1_id, c1_extra, vc2_id, c2_extra, event, round, vod_date in vods:
        side1 = characters_for(chars, vc1_id, c1_extra)
        side2 = characters_for(chars, vc2_id, c2_extra)
        side1_ids = [vc1_id] + parse_extra_ids(c1_extra)
        side2_ids = [vc2_id] + parse_extra_ids(c2_extra)
        # Make the character order match the search query if it doesn't already.
        swap = (c1_id and c1_id not in side1_ids) or (not c1_id and c2_id and c2_id not in side2_ids)
        if swap:
            p1_tag, p2_tag, side1, side2 = p2_tag, p1_tag, side2, side1
        result.append(Vod(
            url=url,
            round=round,
            p1_tag=p1_tag,
            p2_tag=p2_tag,
            c1_chars=side1,
            c2_chars=side2,
            vod_date=vod_date,
            event_name=event
        ))
    return sort_by_date_and_round(result)

def _two_different_players(matches_a, matches_b):
    """True if there are two different players, one passing each test (a test of None passes anyone).
    matches_a/b: one bool per player, or None."""
    n = len(matches_a or matches_b or [])
    if matches_a is None or matches_b is None:
        found = matches_a or matches_b
        return found is None or any(found)
    return any(matches_a[i] and matches_b[j] for i in range(n) for j in range(n) if i != j)

def search_doubles(p1, p2, c1, c2, event):
    """Doubles VODs, newest first. p1/p2 are parts of player tags and c1/c2 lowercase character names
    ('' for any); each one must match a player in the set, and p1/p2 (and c1/c2) different players.
    The team of the first player or character searched for is listed first."""
    c1_id = get_character_id(c1) if c1 else None
    c2_id = get_character_id(c2) if c2 else None
    if (c1 and not c1_id) or (c2 and not c2_id):
        return []  # Unknown character name.

    rows = get_db().cursor().execute("""
    SELECT d.url, e.name, d.round, d.vod_date,
           a.tag, d.c1_ids, b.tag, d.c2_ids, c.tag, d.c3_ids, x.tag, d.c4_ids
    FROM doubles_vod d
        INNER JOIN event e ON e.id = d.event_id
        INNER JOIN player a ON a.id = d.p1_id
        INNER JOIN player b ON b.id = d.p2_id
        INNER JOIN player c ON c.id = d.p3_id
        INNER JOIN player x ON x.id = d.p4_id
    WHERE e.name LIKE ?;
    """, ('%' + event + '%',)).fetchall()

    chars = character_map()
    result = []
    for url, event_name, round, vod_date, *players in rows:
        tags = players[0::2]
        ids = [parse_extra_ids(c) for c in players[1::2]]

        tag_match = lambda q: [q.lower() in t.lower() for t in tags] if q else None
        char_match = lambda cid: [cid in i for i in ids] if cid else None
        tests = [tag_match(p1), char_match(c1_id), tag_match(p2), char_match(c2_id)]
        if not (_two_different_players(tests[0], tests[2]) and _two_different_players(tests[1], tests[3])):
            continue

        team1 = [(tags[i], [chars[c] for c in ids[i] if c in chars]) for i in (0, 1)]
        team2 = [(tags[i], [chars[c] for c in ids[i] if c in chars]) for i in (2, 3)]
        # Put the team of the first thing searched for first.
        first = next((t for t in tests if t is not None), None)
        if first and not (first[0] or first[1]):
            team1, team2 = team2, team1
        result.append(DoublesVod(url=url, event_name=event_name, team1=team1, team2=team2, round=round, vod_date=vod_date))
    return sort_by_date_and_round(result)

# --- Ordering VODs within an event by round ----------------------------------------------------
# Round labels are free text ("Winners Semi-Finals", "Pool A Losers R2", "Top 8 (Grand Finals"...),
# so they are normalized and scored: higher = later in the event. Results stay newest-first, and
# within one event the latest round (Grand Finals) comes first.

_ROUND_NORMALIZE = [
    (r'grand\s*finals?', 'grand finals'),
    (r"semi[\s-]*(?:finals?|'?s)?", 'semis'),
    (r"quarter[\s-]*(?:finals?|'?s)?", 'quarters'),
    (r'\bfinals?\b', 'finals'),
    (r'\bwf\b', 'winners finals'),
    (r'\blf\b', 'losers finals'),
    (r'\bloser\b', 'losers'),
    (r'\bwinner\b', 'winners'),
    (r'\br(\d+)\b', r'round \1'),
    (r'\btop\s*(\d+)', r'top \1'),
    (r'\b(?:eighths|8ths|eights|t8)\b', 'top 8'),
]

def _round_score(r):
    """Position of the round inside its bracket (pools or main bracket)."""
    side = 'L' if 'losers' in r else 'W' if 'winners' in r else None
    if 'grand finals' in r:
        return 100 if 'reset' in r else 99
    if 'finals' in r:
        return 97 if side == 'L' else 98
    if 'semis' in r:
        return 95 if side == 'L' else 96
    if 'quarters' in r:
        return 93 if side == 'L' else 94
    m = re.search(r'\bround (\d+)', r)
    if m:
        n = int(m.group(1))
        # Losers round n is played around winners round n/2 + 1.
        return 40.5 + n if side == 'L' else 40 + 2 * n
    m = re.search(r'\btop (\d+)', r)
    if m:
        n = int(m.group(1))
        score = {6: 92.5, 8: 92, 12: 88.5, 16: 88, 24: 85, 32: 84}.get(n, 80)
        qualifier = re.search(r'\bqual', r)  # "Qualifier", "Qualifiers", "Qual".
        if qualifier:
            score -= 2  # The match that decides who reaches that top N.
        if side == 'L' and n == 8 and not qualifier:
            score = 91  # Losers top 8 (losers eighths).
        return score - (0.5 if side == 'L' else 0)
    if re.search(r'\bqual', r):
        return 59.5 if side == 'L' else 60  # Last match of a pool.
    return 0

def _round_phase(r):
    """Which part of the event: main bracket, pools/divisions, side brackets, side events."""
    if re.search(r'exhibition|money match|friendlies|\bladder\b', r):
        return -1000
    if re.search(r'\bammy\b|amateur|redemption', r):
        return -800
    m = re.search(r'\bdiv(?:ision)?\.? ?(\d+)', r)
    if m:
        # Division brackets come after pools (division 1 first). A division's own pools, and pool
        # matches that qualify into a division ("Losers Division 2 Qualifier"), stay with pools.
        return (-500 if re.search(r'pool|\bqual', r) else -300) - 10 * int(m.group(1))
    if re.search(r'pool|swiss|placement|relegation', r):
        return -500
    return 0

def round_rank(round_name):
    r = ' '.join((round_name or '').lower().split())
    for pattern, replacement in _ROUND_NORMALIZE:
        r = re.sub(pattern, replacement, r)
    return _round_phase(r) + _round_score(r)

def sort_by_date_and_round(vods):
    """Newest first; VODs from the same day and event go from the latest round to the earliest."""
    vods = sorted(vods, key=lambda v: (v.event_name, -round_rank(v.round)))
    return sorted(vods, key=lambda v: v.vod_date.timestamp() if v.vod_date else float('-inf'), reverse=True)

def parse_date(str):
    vod_parts = list(str.split('/'))
    if vod_parts == 3:
        try:
            month = int(vod_parts[0])
            day = int(vod_parts[1])
            year = int('20' + vod_parts[2])
        except Exception as e:
            print(e)

        return datetime(year, month, day)
    elif vod_parts == 2:
        try:
            month = int(vod_parts[0])
            day = int(vod_parts[1])
            year = datetime.now().year
        except Exception as e:
            print(e)
        return datetime(year, month, day)

    return None

# COMMANDS

@click.command('init-db')
@click.option('--force', '-f', is_flag=True)
def init_db_command(force):
    """Clear the existing data and create new tables."""
    if not force:
        response = input("This is going to drop the database. Type \"confirm\" to confirm: ")
        if response != "confirm":
            print("Aborting.")
            return

    init_db()
    click.echo('Initialized the database.')

@click.command('review-submissions')
def review_submissions_command():
    db = get_db()
    submissions = db.cursor().execute("SELECT id,url,p1,c1,p2,c2,round,event,date FROM submission WHERE status = ?;", (NOT_REVIEWED_STATUS,)).fetchall()
    click.echo(f"{len(submissions)} submissions to review.")
    # TODO: Support dates.
    for (id,url,p1,c1,p2,c2,round,event,date_str) in submissions:
        while True:
            # Build the info string.
            def display_info(id, url, p1, c1, p2, c2, event, round, date_str):
                info = f"ID={id} URL={url}"
                if p1:
                    info += f" p1=\"{p1}\""
                if c1:
                    info += f" c1=\"{c1}\""
                if p2:
                    info += f" p2=\"{p2}\""
                if c2:
                    info += f" c2=\"{c2}\""
                if event:
                    info += f" event=\"{event}\""
                if round:
                    info += f" round=\"{round}\""
                if date_str:
                    info += f" date=\"{date_str}\""
                click.echo(info)
            display_info(id, url, p1, c1, p2, c2, event, round, date_str)
            action = input("Approve [A] Edit [E] Skip [S] Reject [R]: ").lower()
            if action == 'a':
                event_id = ensure_event(event)
                p1_id = ensure_player(p1)
                p2_id = ensure_player(p2)
                c1_id = get_character_id(c1) or ''
                c2_id = get_character_id(c2) or ''
                vod_date = parse_date(date_str) or None
                db.cursor().execute('UPDATE submission SET status = ? WHERE id = ?;', (APPROVED_STATUS, id,))
                db.cursor().execute('''
                                    INSERT INTO vod (game_id, event_id, url, p1_id, p2_id, c1_id, c2_id, round, vod_date)
                                    VALUES          (?,       ?,        ?,   ?,     ?,     ?,     ?,     ?,     ?);''',
                                    (PROJECT_PLUS, event_id, url, p1_id, p2_id, c1_id, c2_id, round, vod_date.isoformat() if vod_date else ''))
                db.commit()
                break
            elif action == 'r':
                db.cursor().execute('UPDATE submission SET status = ? WHERE id = ?;', (REJECTED_STATUS, id,))
                db.commit()
                break
            elif action == 's':
                break
            elif action == 'e':
                url = prompt('URL', url)
                p1 = prompt('Player 1', p1)
                c1 = prompt('Char 1', c1)
                p2 = prompt('Player 2', p2)
                c2 = prompt('Char 2', c2)
                event = prompt('Event', event)
                round = prompt('Round', round)

                date_str = prompt('Date (MM/DD/YY)', date_str)
                vod_date = parse_date(date_str) or None

                display_info(id, url, p1, c1, p2, c2, event, round, date_str)
                response = input('Commit this to the database? [y/n] ')
                if response in ['y', 'yes']:
                    p1_id = ensure_player(p1)
                    p2_id = ensure_player(p2)
                    c1_id = get_character_id(c1)
                    c2_id = get_character_id(c2)
                    event_id = ensure_event(event)

                    db.cursor().execute('''
                        INSERT INTO vod (game_id, event_id, url, p1_id, p2_id, c1_id, c2_id, round, vod_date)
                        VALUES          (?,       ?,        ?,   ?,     ?,     ?,     ?,     ?,     ?);''',
                        (PROJECT_PLUS, event_id, url, p1_id, p2_id, c1_id, c2_id, round, vod_date.isoformat() if vod_date else ''))
                    
                    db.commit()

                break
            else:
                click.echo('Unknown action.')

class SheetError(Exception):
    pass

DOUBLES_COLUMNS = 12  # See DOUBLES_HEADER in utils/authenticate_google_sheet.py.

@dataclass
class IngestResult:
    vods: int = 0                 # Singles VODs added.
    doubles: int = 0              # Doubles VODs added.
    malformed: list = field(default_factory=list)          # Singles sheet rows that were skipped.
    doubles_malformed: list = field(default_factory=list)  # Doubles sheet rows that were skipped.
    has_doubles_sheet: bool = False  # False: the spreadsheet has no doubles worksheet, so doubles were left alone.

def character_ids_cell(name):
    """A sheet character cell as stored in doubles_vod.cN_ids: "8" or "8,22", or None if empty/unknown."""
    return ','.join(str(i) for i in get_character_ids(name)) or None

def ingest_sheet(replace=False):
    """Adds the Google Sheet's VODs to the vod table, and its doubles to the doubles_vod table.

    By default only rows whose URL isn't in the table yet are added. With replace=True the tables
    are rebuilt from the sheet, so rows edited or deleted on the sheet are updated or removed too.
    Everything happens in one transaction: if anything fails, the tables are left as they were.
    """
    # Call Google Sheets Authentication helper to get the sheet object.
    sheet = get_vods_sheet()

    if not sheet:
        raise SheetError('Could not open the VODs Google Sheet.')

    click.echo('Fetching data from Google Sheet...')
    all_data = sheet.get_all_values()
    data_rows = all_data[1:]  # skip header row

    result = IngestResult()
    result.malformed = [row for row in data_rows if len(row) < 8]
    rows = [row[:8] for row in data_rows if len(row) >= 8 and row[0].strip()]
    if replace and not rows:
        raise SheetError('The sheet has no VODs, so the table was not rebuilt.')

    doubles_sheet = get_doubles_sheet()
    doubles_rows = []
    if doubles_sheet:
        result.has_doubles_sheet = True
        for row in doubles_sheet.get_all_values()[1:]:
            row = (row + [''] * DOUBLES_COLUMNS)[:DOUBLES_COLUMNS]
            if not row[0].strip():
                continue
            # URL, the four players and the event are required.
            if not all(row[i].strip() for i in (0, 1, 3, 5, 7, 9)):
                result.doubles_malformed.append(row)
                continue
            doubles_rows.append(row)

    db = get_db()
    num_vods = 0
    try:
        if replace:
            db.cursor().execute("DELETE FROM vod;")
            if doubles_sheet:
                db.cursor().execute("DELETE FROM doubles_vod;")
        for url, p1, c1, p2, c2, event, round, vod_time in rows:
            if vod_exists(url):
                continue

            p1_id = ensure_player(p1)
            p2_id = ensure_player(p2)
            event_id = ensure_event(event)
            c1_id, c1_extra = split_characters(c1)
            c2_id, c2_extra = split_characters(c2)

            num_vods += 1
            db.cursor().execute("""
                                INSERT INTO vod (game_id, event_id, url, p1_id, p2_id, c1_id, c2_id, c1_extra_ids, c2_extra_ids, round, vod_date)
                                VALUES          (?,       ?,        ?,   ?,     ?,     ?,     ?,     ?,            ?,            ?,     ?);
                                """, (PROJECT_PLUS, event_id, url, p1_id, p2_id, c1_id, c2_id, c1_extra, c2_extra, round, vod_time,))
        result.vods = num_vods

        for url, p1, c1, p2, c2, p3, c3, p4, c4, event, round, vod_time in doubles_rows:
            url = url.strip()
            if db.cursor().execute("SELECT 1 FROM doubles_vod WHERE url = ? LIMIT 1;", (url,)).fetchone():
                continue
            db.cursor().execute("""
                INSERT INTO doubles_vod (game_id, event_id, url, p1_id, c1_ids, p2_id, c2_ids, p3_id, c3_ids, p4_id, c4_ids, round, vod_date)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """, (PROJECT_PLUS, ensure_event(event.strip()), url,
                      ensure_player(p1.strip()), character_ids_cell(c1), ensure_player(p2.strip()), character_ids_cell(c2),
                      ensure_player(p3.strip()), character_ids_cell(c3), ensure_player(p4.strip()), character_ids_cell(c4),
                      round.strip(), vod_time.strip() or None))
            result.doubles += 1

        # Update the last updated date in the metadata table.
        today = datetime.now().strftime('%Y-%m-%d')
        db.cursor().execute("""
        INSERT OR REPLACE INTO metadata (key, value)
        VALUES (?, ?)
        """, ("last_updated", today))

        db.commit()
    except Exception:
        db.rollback()
        raise

    return result

@click.command('ingest-sheet')
@click.option('--replace', is_flag=True, help='Rebuild the VOD tables from the sheet, applying edits and deletions.')
def ingest_sheet_command(replace):
    try:
        result = ingest_sheet(replace=replace)
    except SheetError as e:
        click.echo(e)
        return

    for row in result.malformed:
        click.echo(f'Skipping malformed row: {row}')
    for row in result.doubles_malformed:
        click.echo(f'Skipping malformed doubles row: {row}')
    click.echo(f'Ingested {result.vods} vods from Google Sheets.')
    if result.has_doubles_sheet:
        click.echo(f'Ingested {result.doubles} doubles vods from Google Sheets.')
    else:
        click.echo('The sheet has no doubles worksheet; doubles were not changed.')

@click.command('ingest-csv')
@click.argument('filename', required=False)
def ingest_csv_command(filename: str | None):
    import csv

    if filename is None:
        filename = "./data/vods.csv"

    db = get_db()
    num_vods = 0
    with open(filename) as csvfile:
        for url, p1, c1, p2, c2, event, round, vod_time in csv.reader(csvfile):
            if url.strip().lower() == 'url':
                continue  # Header row.
            if vod_exists(url):
                # click.echo(f"Skipping existing vod {url}.")
                continue

            p1_id = ensure_player(p1)
            p2_id = ensure_player(p2)
            event_id = ensure_event(event)
            c1_id, c1_extra = split_characters(c1)
            c2_id, c2_extra = split_characters(c2)

            num_vods += 1
            db.cursor().execute("""
                              INSERT INTO vod (game_id, event_id, url, p1_id, p2_id, c1_id, c2_id, c1_extra_ids, c2_extra_ids, round, vod_date)
                              VALUES          (?,       ?,        ?,   ?,     ?,     ?,     ?,     ?,            ?,            ?,     ?);
                              """, (PROJECT_PLUS, event_id, url, p1_id, p2_id, c1_id, c2_id, c1_extra, c2_extra, round, vod_time,))
    db.commit()
    click.echo(f"Ingested {num_vods} vods.")

@click.command('ingest-channel')
@click.argument('channel_id')
@click.argument('query')
@click.argument('format')
def ingest_channel_command(channel_id, query, format):
    import googleapiclient.discovery
    import googleapiclient.errors
    import os

    scopes = ["https://www.googleapis.com/auth/youtube.readonly"]

    # Disable OAuthlib's HTTPS verification when running locally.
    # *DO NOT* leave this option enabled in production.
    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

    api_service_name = "youtube"
    api_version = "v3"
    api_key = None
    with open('youtube_api_key') as f:
        api_key = f.readline().strip()

    youtube = googleapiclient.discovery.build(
        api_service_name, api_version, developerKey=api_key)

    def get_page(page_token=None):
        request = youtube.search().list(
            part="snippet",
            maxResults=50,
            channelId=channel_id,
            q=query,
            pageToken=page_token
        )
        return request.execute()

    format_regex_str = title_query_to_regex_str(format)
    print(format_regex_str)
    format_regex = re.compile(format_regex_str)

    db = get_db()

    def ingest_page(page):
        items = page.get('items')
        if not items:
            return []
        
        results = []
        for item in items:
            # Ignore playlists, just grab videos.
            if not item.get('id') or not item['id'].get('videoId'):
                continue
            video_id = item['id']['videoId']
            url = f"https://www.youtube.com/watch?v={video_id}"
            snippet = item['snippet']
            published_at = snippet['publishedAt']
            title = snippet['title']

            existing_vod = db.cursor().execute("SELECT id from vod WHERE url = ? LIMIT 1;", (url,)).fetchone()
            if existing_vod:
                click.echo(f'ALREADY PRESENT: {title}')
                continue

            info = parse_vod_title(title, url, format_regex)
            if not info:
                click.echo(f'DOES NOT MATCH: {title}')
                continue
            if not info.c1_id or not info.c2_id:
                continue

            result = f'p1={info.p1} c1={info.c1} p2={info.p2} c2={info.c2} event={info.event} round={info.round} vod_date={published_at} url={url}'
            click.echo(result)
            results.append(result)

            db.cursor().execute("""
                              INSERT INTO vod (game_id, event_id, url, p1_id, p2_id, c1_id, c2_id, vod_date, round)
                              VALUES          (?,       ?,        ?,   ?,     ?,     ?,     ?,     ?,        ?);
                              """, (PROJECT_PLUS, info.event_id, url, info.p1_id, info.p2_id, info.c1_id, info.c2_id, published_at, info.round,))
        
        return results

    
    page = get_page()
    results = []
    results += ingest_page(page)
    while page.get('nextPageToken'):
        page = get_page(page['nextPageToken'])
        results += ingest_page(page)
    
    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "0"

    click.echo('\n'.join(results))
    response = input(f'Are you sure you want to commit {len(results)} VODs? [y/n] ')
    if response in ['y', 'yes']:
        db.commit()

        # Update the last updated date in the metadata table.
        today = datetime.now().strftime('%Y-%m-%d')

        cursor = db.cursor()

        cursor.execute("""
        INSERT OR REPLACE INTO metadata (key, value)
        VALUES (?, ?)
        """, ("last_updated", today))

        db.commit()

    else:
        click.echo('Aborting.')
        return

@click.command('ingest-playlist')
@click.argument('playlist_url')
@click.argument('event_name')
@click.argument('format_str')
def ingest_playlist_command(playlist_url, event_name, format_str):
    import googleapiclient.discovery
    import googleapiclient.errors
    import re
    from urllib.parse import urlparse, parse_qs

    format_regex = re.compile(title_query_to_regex_str(format_str))

    api_service_name = "youtube"
    api_version = "v3"
    api_key = None
    with open('youtube_api_key') as f:
        api_key = f.readline().strip()

    youtube = googleapiclient.discovery.build(
        api_service_name, api_version, developerKey=api_key
    )

    # get playlist ID
    query = parse_qs(urlparse(playlist_url).query)
    playlist_id = query.get("list", [None])[0]
    if not playlist_id:
        click.echo("Invalid playlist URL")
        return

    db = get_db()

    def get_page(page_token=None):
        request = youtube.playlistItems().list(
            part="snippet",
            maxResults=50,
            playlistId=playlist_id,
            pageToken=page_token
        )
        return request.execute()

    def ingest_page(page):
        items = page.get('items')
        if not items:
            return []

        results = []
        for item in items:
            snippet = item['snippet']
            video_id = snippet['resourceId']['videoId']
            url = f"https://www.youtube.com/watch?v={video_id}"
            published_at = snippet['publishedAt']
            title = snippet['title']

            existing_vod = db.cursor().execute(
                "SELECT id FROM vod WHERE url = ? LIMIT 1;", (url,)
            ).fetchone()
            if existing_vod:
                click.echo(f'ALREADY PRESENT: {title}')
                continue

            info = parse_vod_title(title, url, format_regex, event_name)
            if not info:
                click.echo(f'DOES NOT MATCH: {title}')
                continue

            if not info.c1_id or not info.c2_id:
                continue
                
            result = f'INGESTED: {info.p1} ({info.c1}) vs {info.p2} ({info.c2}) - {info.round} [{published_at}]'
            click.echo(result)
            results.append(result)

            db.cursor().execute("""
                INSERT INTO vod (game_id, event_id, url, p1_id, p2_id, c1_id, c2_id, vod_date, round)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
            """, (PROJECT_PLUS, info.event_id, url, info.p1_id, info.p2_id, info.c1_id, info.c2_id, published_at, info.round,))

        return results

    page = get_page()
    results = []
    results += ingest_page(page)
    while page.get('nextPageToken'):
        page = get_page(page['nextPageToken'])
        results += ingest_page(page)

    click.echo(f'\nTotal VODs ready to commit: {len(results)}')
    response = input(f'Are you sure you want to commit {len(results)} VODs? [y/n] ')
    if response.lower() in ['y', 'yes']:
        db.commit()

        # Update the last updated date in the metadata table.
        today = datetime.now().strftime('%Y-%m-%d')

        cursor = db.cursor()

        cursor.execute("""
        INSERT OR REPLACE INTO metadata (key, value)
        VALUES (?, ?)
        """, ("last_updated", today))

        db.commit()

        click.echo('Committed successfully!')
    else:
        click.echo('Aborting.')

@click.command('export-csv')
@click.argument('filename', required=False)
def export_vods_command(filename: str | None):
    import csv

    if filename is None:
        filename = "./data/vods.csv"

    db = get_db()
    vods = db.cursor().execute("""
    SELECT vod.id, vod.url, p1.tag, p2.tag, vod.c1_id, vod.c1_extra_ids, vod.c2_id, vod.c2_extra_ids, e.name, vod.round, vod.vod_date
    FROM vod
        INNER JOIN event e ON e.id = vod.event_id
        INNER JOIN player p1 ON p1.id = vod.p1_id
        INNER JOIN player p2 ON p2.id = vod.p2_id
        INNER JOIN game_character c1 ON c1.id = vod.c1_id
        INNER JOIN game_character c2 ON c2.id = vod.c2_id
    ORDER BY vod_date ASC
    """, ()).fetchall()
    with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
        vod_writer = csv.writer(csvfile)
        chars = character_map()
        for id, url, p1_tag, p2_tag, c1_id, c1_extra, c2_id, c2_extra, event_name, round, vod_date in vods:
            c1_name = ', '.join(name for name, _ in characters_for(chars, c1_id, c1_extra))
            c2_name = ', '.join(name for name, _ in characters_for(chars, c2_id, c2_extra))
            row = [url, p1_tag, c1_name, p2_tag, c2_name, event_name, round if round else '', vod_date if vod_date else '']
            vod_writer.writerow(row)

@click.command('export-sheet')
def export_sheet_command():

    db = get_db()
    vods = db.cursor().execute("""
    SELECT vod.id, vod.url, p1.tag, p2.tag, vod.c1_id, vod.c1_extra_ids, vod.c2_id, vod.c2_extra_ids, e.name, vod.round, vod.vod_date
    FROM vod
        INNER JOIN event e ON e.id = vod.event_id
        INNER JOIN player p1 ON p1.id = vod.p1_id
        INNER JOIN player p2 ON p2.id = vod.p2_id
        INNER JOIN game_character c1 ON c1.id = vod.c1_id
        INNER JOIN game_character c2 ON c2.id = vod.c2_id
    ORDER BY vod_date ASC
    """, ()).fetchall()

    # Call Google Sheets Authentication helper to get the sheet object.

    sheet = get_vods_sheet()

    if not sheet:
        click.echo('Sheet not found!')
        return
    
    rows= sheet.get_all_values()
    
    # Build the data rows
    data_rows = []
    chars = character_map()
    for id, url, p1_tag, p2_tag, c1_id, c1_extra, c2_id, c2_extra, event_name, round, vod_date in vods:
        c1_name = ', '.join(name for name, _ in characters_for(chars, c1_id, c1_extra))
        c2_name = ', '.join(name for name, _ in characters_for(chars, c2_id, c2_extra))
        # Convert datetime to string if needed
        if isinstance(vod_date, datetime):
            vod_date_str = vod_date.isoformat()
        else:
            vod_date_str = str(vod_date) if vod_date else ''
        
        row = [str(url), str(p1_tag), str(c1_name), str(p2_tag), str(c2_name), str(event_name), str(round) if round else '', vod_date_str]
        data_rows.append(row)
    
    try:
        # Clear all cells except the header (row 1)
        click.echo('Clearing existing data from Google Sheet...')
        current_values = sheet.get_all_values()
        
        if len(current_values) > 1:
            # Clear rows 2 onwards
            sheet.batch_clear([f'A2:H{len(current_values)}'])
        
        # Append the data to the sheet
        if len(data_rows) > 0:
            sheet.append_rows(data_rows, value_input_option='RAW')
        
        click.echo(f'Exported {len(data_rows)} VODs to Google Sheet')
    except Exception as e:
        click.echo(f'Error updating Google Sheet: {e}')

@click.command('extract-vods')
@click.argument('vod_url')
@click.argument('event')
def extract_vods_v1_command(vod_url, event):
    """Analyzes a vod for player names and characters.

    This is an MVP implementation that requires a Gemini API key.
    
    Example:
    
        flask extract-vods "https://www.youtube.com/watch?v=gWtNu_6hoDY" "Wasteland Warriors #22"
    """
    from google import genai
    import googleapiclient.discovery
    import googleapiclient.errors
    import time
    import json

    print("Fetching the video publish date...")
    yt_api_service_name = "youtube"
    yt_api_version = "v3"
    yt_api_key = None
    with open('youtube_api_key') as f:
        yt_api_key = f.readline().strip()
    youtube = googleapiclient.discovery.build(
        yt_api_service_name, yt_api_version, developerKey=yt_api_key
    )
    yt_request = youtube.videos().list(
        part="snippet,contentDetails,statistics",
        id=vod_url.split('?v=')[1]
    )
    yt_response = yt_request.execute()
    vod_date = yt_response.get('items')[0].get('snippet').get('publishedAt')
    duration_iso = yt_response.get('items')[0].get('contentDetails').get('duration')
    duration = parse_iso8601_duration(duration_iso)

    # Common bad readings that we have to tell the model to watch out for.
    # TODO: Unused right now because my logic for inserting it breaks with
    # Python 3.10 (which is what PythonAnywhere uses).
    #   File "/home/akbiggs/mysite/db.py", line 700
    #    Some common player tag errors and their corrections: [{','.join(f'\'{k}\' -> \'{v}\'' for k, v in BAD_READINGS.items())}]""")
    #      SyntaxError: f-string expression part cannot include a backslash
    BAD_READINGS = {
        'Cpuo': 'CPU0',
        'Sawstepp': 'Sawstep',
    }

    # If you try to run a video that is too long through Gemini's API, the API
    # call will fail with an internal error with no additional details.
    # To work around this, we split the analysis into multiple Gemini API calls
    # if it exceeds MAX_DURATION_SECONDS_PER_REQUEST.
    MAX_DURATION_SECONDS_PER_REQUEST = 3200
    num_genai_calls = math.ceil(duration.total_seconds() / MAX_DURATION_SECONDS_PER_REQUEST) # TODO: cleanup
    if num_genai_calls > 1:
        print(f'Splitting the analysis into {num_genai_calls} Gemini API calls.')

    def analyze_chunk(n, matches, start_seconds, end_seconds):
        start = time.time()

        genai_client = None
        with open('gemini_api_key') as f:
            api_key = f.readline().strip()
            genai_client = genai.Client(api_key=api_key)

        # Sometimes during later API calls, Gemini seems to lose track of what
        # the timestamp should be and reports super early timestamps, screwing
        # things up. So for any chunk after the first chunk, we show it some of
        # the existing response that it is adding to, so it hopefully remains
        # more consistent from call to call.
        prelude = ""
        if n > 0:
            prelude = f"""You are in the middle of a Gemini video analysis to find timestamps where matches begin in a competitive tournament video. Previous Gemini API calls have found some earlier matches.
            
You are analyzing the range {start_seconds} to {end_seconds}, while the previous Gemini API call analyzed the range {start_seconds - MAX_DURATION_SECONDS_PER_REQUEST} to {end_seconds - MAX_DURATION_SECONDS_PER_REQUEST}. The timestamps you return should fall within your designated analysis range.

If it helps improve the analysis, I've noticed from running these prompts on you many times that your analysis is very accurate for earlier timestamps (in fact it is usually pinpoint precise for the first match) and wildly inaccurate with later timestamps (for example the timestamp starts in the middle of the wrong match instead of the beginning of the right match). I'm not sure if that gives you a clue to improve your accuracy. I am looking for accuracy over speed here.

The results from the previous API calls follow. Your timestamps should not be lower than the last result's timestamp. Bad timestamps have been a frequent bug when I prompt you without this context.

```
{matches}
```

The rest of this prompt is the original prompt for the first Gemini API call for this tournament, which you should follow.

"""

        response = genai_client.models.generate_content(
            model='models/gemini-2.5-pro',
            contents=genai.types.Content(
                parts=[
                    genai.types.Part(
                        file_data=genai.types.FileData(file_uri=vod_url),
                        video_metadata=genai.types.VideoMetadata(
                            start_offset=f'{start_seconds}s',
                            end_offset=f'{end_seconds}s',
                            fps=0.005,
                        )
                    ),
                    genai.types.Part(text=prelude + f"""Whenever a new match begins in the video, tell me the tags of the players that are playing in this match, what round it is and what characters they are playing, and the playback time when the match began.

There are several factors that indicate that a match has begun. All of these criteria must be met:

- The game count reads 0 for both players.
- The percentage count reads 0 for both players.
- At least one of the player names has changed recently.

The player tags and round name are located at the top of the video.
Player tags and round names should be formatted as proper names (not all-caps).
Sometimes player tags will start with a different colored word. This is a sponsor title and it should be omitted from the player tag.
The character names are located at the bottom of the video. The character names are on the same side as the respective player names.
The YouTube playback time must be in seconds.
""")
                ]
            ),
            # I tried for a while to get Gemini to consistently give me back structured text just using my
            # prompt, but it kept inserting backticks and dashes and other annoying things.
            # After a while I gave up, so here I require a JSON schema for the output that looks like:
            # [ { time, p1, p2, c1, c2, round (optional) } ]
            config=genai.types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema={
                    'type': 'ARRAY',
                    'items': {
                        'type': 'OBJECT',
                        'properties': {
                            'time': {'type': 'INTEGER', 'format': 'int32'},
                            'player1': {'type': 'STRING'},
                            'player2': {'type': 'STRING'},
                            'character1': {'type': 'STRING'},
                            'character2': {'type': 'STRING'},
                            'round': {'type': 'STRING'},
                        },
                        'required': ['time', 'player1', 'player2', 'character1', 'character2']
                    }
                }
            )
        )

        print(f'Finished Gemini call in {(time.time() - start):.2f} seconds.')
        print(response.text)
        return json.loads(response.text)

    matches = []
    # Uncomment these lines (and comment out the for-loop below) to test with a
    # specific time range. This is useful for testing changes quickly and with
    # less API quota, as analyzing a full event vod uses a significant number of
    # tokens and takes a while.
    # print("Analyzing the video for matches using Gemini. This usually takes a few minutes...")
    # matches = analyze_chunk(0, 1200)
    for n in range(0, num_genai_calls):
        print(f'Call {n+1}/{num_genai_calls}: Calling Gemini to analyze the video. This usually takes a few minutes...')
        matches += analyze_chunk(
            n=n,
            matches=matches,
            start_seconds=n * MAX_DURATION_SECONDS_PER_REQUEST,
            end_seconds=min(duration.total_seconds(), (n+1) * MAX_DURATION_SECONDS_PER_REQUEST))
    
    # Parse the Gemini response into individual vods.
    db = get_db()
    results = []
    seen_sets = [] # [(p1, p2, round)]
    matches.sort(key=lambda x: x.get('time'))
    print('Debugging all matches...')
    print(matches)
    for match in matches:
        t = match.get('time')
        url = vod_url + f"&t={t}"

        existing_vod = db.cursor().execute("SELECT id from vod WHERE url = ? LIMIT 1;", (url,)).fetchone()
        if existing_vod:
            click.echo(f'ALREADY PRESENT: {match}')
            continue

        if not match.get('character1') or not match.get('character2') or not match.get('player1') or not match.get('player2'):
            click.echo(f'MISSING DATA: {match}')
            continue

        p1 = match['player1']
        c1 = match['character1']
        p2 = match['player2']
        c2 = match['character2']
        round = match.get('round')

        result = f'p1={p1} c1={c1} p2={p2} c2={c2} event={event} round={round} vod_date={vod_date} url={url}'
        # A vod starts on the first game of the set, i.e. don't add matches that have the same players and round name.
        # This is only necessary because I can't get Gemini to omit later matches in a set in its response.
        already_added = any(p1 == seen_p1 and p2 == seen_p2 and round == seen_round for (seen_p1, seen_p2, seen_round) in seen_sets)
        if already_added:
            continue
        seen_sets.append((p1, p2, round))

        click.echo(result)
        results.append(result)

        event_id = ensure_event(event)
        p1_id = ensure_player(p1)
        p2_id = ensure_player(p2)
        c1_id = get_character_id(c1)
        c2_id = get_character_id(c2)

        if not c1_id or not c2_id:
            continue     

        db.cursor().execute("""
                            INSERT INTO vod (game_id, event_id, url, p1_id, p2_id, c1_id, c2_id, vod_date, round)
                            VALUES          (?,       ?,        ?,   ?,     ?,     ?,     ?,     ?,        ?);
                            """, (PROJECT_PLUS, event_id, url, p1_id, p2_id, c1_id, c2_id, vod_date, round,))

    response = input(f'Are you sure you want to commit {len(results)} VODs? [y/n] ')
    if response.lower() in ['y', 'yes']:
        db.commit()
        click.echo('Committed successfully!')
    else:
        click.echo('Aborting.')

@click.command('ingest-multi-vod')
@click.argument('multi_vod_url')
@click.argument('event')
@click.argument('title_format')
@click.argument('datetime_str')
@click.argument('filename')
def ingest_multi_vod_command(multi_vod_url, event, datetime_str, title_format, filename):
    """Splits a single VOD into multiple VODs from a description file.
    
    Example:

        flask ingest-multi-vod "https://www.youtube.com/watch?v=blah" "CEO 2025" "%P1 (%C1) %V %P2 (%C2)" "2025-06-17 21:33:44+00:00" description.txt

    where description.txt is lines in the format:

        00:00 Alex (Falco) vs. Bob (Marth)
        43:20 Cynthia (Lucas) vs. Dylan (Wolf)
    """
    results = []
    with open(filename, 'r') as f:
        db = get_db()

        format_regex_str = title_query_to_regex_str(title_format)
        format_regex = re.compile(format_regex_str)

        for line in f.readlines():
            line = line.strip()
            line_parts = line.split(' ')
            timestamp, title = line_parts[0], ' '.join(line_parts[1:])
            timestamp_parts = timestamp.split(':')
            time = 0
            if len(timestamp_parts) == 1:
                time = int(timestamp_parts[0])
            elif len(timestamp_parts) == 2:
                time = int(timestamp_parts[0]) * 60 + int(timestamp_parts[1])
            elif len(timestamp_parts) == 3:
                time = int(timestamp_parts[0]) * 3600 + int(timestamp_parts[1]) * 60 + int(timestamp_parts[2])
            else:
                click.echo(f'UNKNOWN TIMESTAMP FORMAT: {timestamp}.')
            
            url = multi_vod_url + f"&t={time}"

            existing_vod = db.cursor().execute("SELECT id from vod WHERE url = ? LIMIT 1;", (url,)).fetchone()
            if existing_vod:
                click.echo(f'ALREADY PRESENT: {title}')
                continue            

            info = parse_vod_title(title, url, format_regex, default_event_name=event)
            if not info:
                click.echo(f'DOES NOT MATCH: {title}')
                continue
            if not info.c1_id or not info.c2_id:
                continue

            result = f'p1={info.p1} c1={info.c1} p2={info.p2} c2={info.c2} event={info.event} round={info.round} vod_date={datetime_str} url={url}'
            results.append(result)

            db.cursor().execute("""
                              INSERT INTO vod (game_id, event_id, url, p1_id, p2_id, c1_id, c2_id, vod_date, round)
                              VALUES          (?,       ?,        ?,   ?,     ?,     ?,     ?,     ?,        ?);
                              """, (PROJECT_PLUS, info.event_id, url, info.p1_id, info.p2_id, info.c1_id, info.c2_id, datetime_str, info.round,))

    click.echo('\n'.join(results))
    response = input(f'Are you sure you want to commit {len(results)} VODs? [y/n] ')
    if response in ['y', 'yes']:
        db.commit()

        # Update the last updated date in the metadata table.
        today = datetime.now().strftime('%Y-%m-%d')

        cursor = get_db().cursor()

        cursor.execute("""
        INSERT OR REPLACE INTO metadata (key, value)
        VALUES (?, ?)
        """, ("last_updated", today))

        get_db().commit()

        click.echo('Committed successfully!')
    else:
        click.echo('Aborting.')
        return

def title_query_to_regex_str(query):
    """Converts queries like "%P1 (%C1) %V %P2 (%C2)" into a regex str."""
    return (re.escape(query)
                    .replace('%SIDE', r'(([\s*W\s*])|([\s*L\s*]))')
                    .replace('%E', r'(?P<event>[\w\s\+\-#&;:@\'\(\)\.\,~/~]+)')
                    .replace('%P1', r'(?P<p1>[\s*\w\$|&;:~!?#.@\-\+]+)')
                    .replace('%P2', r'(?P<p2>[\s*\w\$|&;:~!?#.@\-\+]+)')
                    .replace('%C1', r'(?P<c1>[\s*\w/*,*]+)')
                    .replace('%C2', r'(?P<c2>[\s*\w/*,*]+)')
                    .replace('%V', '((vs.)|(vs)|(Vs.)|(VS.)|(Vs)|(VS))')
                    .replace('%PP', r'((Project\s*\+)|(PROJECT\s*\+)|(Project Plus)|(PROJECT PLUS)|(P\+)|(PPlus)|(PPLUS))?')
                    .replace('%R', r'(?P<round>[\s*\(*\s*\w\-#&;\)*]+)'))

def parse_vod_title(title, url, format_regex, default_event_name="Unknown"):
    info = format_regex.match(title.strip())
    if not info:
        return None
    
    p1 = info.group('p1')
    p2 = info.group('p2')

    c1 = None
    if info.groupdict().get('c1'):
        c1 = info.group('c1').lower().split(',')[0].split('/')[0].replace('P1 ', '').replace('P2 ', '')
    else:
        c1 = prompt(f"c1 for {url}")
    c2 = None
    if info.groupdict().get('c2'):
        c2 = info.group('c2').lower().split(',')[0].split('/')[0].replace('P1 ', '').replace('P2 ', '')
    else:
        c2 = prompt(f"c2 for {url}")
    event = info.groupdict().get('event') or default_event_name
    round = info.groupdict().get('round') or ''

    # TODO: Parse round name info.
    event_id = ensure_event(event)
    p1_id = ensure_player(p1)
    p2_id = ensure_player(p2)
    c1_id = get_character_id(c1)
    c2_id = get_character_id(c2)

    return ParsedVodTitle(
        p1=p1,
        p1_id=p1_id,
        p2=p2,
        p2_id=p2_id,
        c1=c1,
        c1_id=c1_id,
        c2=c2,
        c2_id=c2_id,
        event=event,
        event_id=event_id,
        round=round
    )

def load_patches():
    patches = []
    with open('data/patches.txt') as f:
        lines = f.readlines()
        for line in lines:
            line = line.strip()
            if line.startswith('#'):
                continue
            name, date, url = line.split(',')
            patches.append(Patch(
                name=name,
                date=datetime.strptime(date, "%m/%d/%y").astimezone(timezone.utc),
                url=url))

    return patches

def find_patch(vod_date, patches):
    """The newest patch released on or before vod_date, or None."""
    if not vod_date:
        return None
    return next((p for p in sorted(patches, key=lambda p: p.date, reverse=True) if vod_date >= p.date), None)

def patch_doubles(vods, patches):
    """Sets patch_name / patch_url on DoublesVods (in place) and returns them."""
    for vod in vods:
        patch = find_patch(vod.vod_date, patches)
        vod.patch_name = patch.name if patch else None
        vod.patch_url = patch.url if patch else None
    return vods

def patch_vods(vods, patches):
    patched_vods = []

    # Organize patches by date (descending).
    patches.sort(key=lambda p: p.date, reverse=True)

    for vod in vods:
        found_patch = None
        for patch in patches:
            if vod.vod_date >= patch.date:
                found_patch = patch
                break
        patched_vods.append(VodAndPatch(
            url=vod.url,
            round=vod.round,
            p1_tag=vod.p1_tag,
            p2_tag=vod.p2_tag,
            c1_chars=vod.c1_chars,
            c2_chars=vod.c2_chars,
            vod_date=vod.vod_date,
            event_name=vod.event_name,
            patch_name=found_patch.name if found_patch else None,
            patch_url=found_patch.url if found_patch else None
        ))
    
    return patched_vods

# Thanks to https://stackoverflow.com/a/77332099.
def parse_iso8601_duration(duration: str) -> timedelta:    
    pattern = r"^P(?:(?P<days>\d+\.\d+|\d*?)D)?T?(?:(?P<hours>\d+\.\d+|\d*?)H)?(?:(?P<minutes>\d+\.\d+|\d*?)M)?(?:(?P<seconds>\d+\.\d+|\d*?)S)?$"
    match = re.match(pattern, duration)
    if not match:
        raise ValueError(f"Invalid ISO 8601 duration: {duration}")
    parts = {k: float(v) for k, v in match.groupdict("0").items()}
    return timedelta(**parts)

def prompt(text, default=None):
    value = input(f'{text} ' + (f'[{default}]' if default else '') + ': ')
    return value if value else default
    
# Google Sheets Stuff

@click.command('pull-sheet-to-csv')
def pull_sheet_csv_command(path: str | None = None):
    """Pull data from the Google Sheet and update vods.csv"""
    from google.oauth2.service_account import Credentials
    import csv

    if path is None:
        path = './data/vods.csv'
    csv_path = path
    
    sheet= get_vods_sheet()

    if not sheet:
        click.echo('Sheet not found!')
        return
    
    # Get data from the sheet
    all_values = sheet.get_all_values()
    if not all_values:
        click.echo('Sheet is empty!')
        return
    
    # Skip header row
    data_rows = all_values[1:]
    
    try:
        with open(csv_path, 'w', newline='', encoding='utf-8') as csvfile:
            writer = csv.writer(csvfile)
            for row in data_rows:
                # Only write non-empty rows
                if any(row):
                    writer.writerow(row)
        
        click.echo(f'Successfully synced {len(data_rows)} rows from Google Sheet to {csv_path}')
    except Exception as e:
        click.echo(f'Error writing to CSV: {e}')

@click.command('push-csv-to-sheet')
def push_csv_sheet_command(path: str | None = None):
    """Push vods.csv data to Google Sheet"""
    from google.oauth2.service_account import Credentials
    import csv
    
    if path is None:
        path = './data/vods.csv'
    
    csv_path = path
    try:
        with open(csv_path, 'r', encoding='utf-8') as csvfile:
            reader = csv.reader(csvfile)
            csv_data = list(reader)
    except FileNotFoundError:
        click.echo(f'Error: {csv_path} not found!')
        return
    except Exception as e:
        click.echo(f'Error reading CSV: {e}')
        return
    
    if not csv_data:
        click.echo('CSV is empty!')
        return
    
    # Call Google Sheets Authentication helper to get the sheet object.
    sheet = get_vods_sheet()
    
    if not sheet:
        click.echo('Sheet not found!')
        return
    
    try:
        # Clear all cells except the header (row 1)
        # Get current data to see how many rows we need to clear
        current_values = sheet.get_all_values()
        
        if len(current_values) > 1:
            # Clear rows 2 onwards using batch_clear instead of delete_rows
            sheet.batch_clear([f'A2:H{len(current_values)}'])
        
        # Append the CSV data
        if len(csv_data) > 0:
            sheet.append_rows(csv_data, value_input_option='RAW')
        
        click.echo(f'Successfully synced {len(csv_data)} rows from {csv_path} to Google Sheet')
    except Exception as e:
        click.echo(f'Error updating sheet: {e}')

def _parse_timestamp(v):
    dt = datetime.fromisoformat(v.decode().replace('Z', '+00:00'))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

sqlite3.register_converter("timestamp", _parse_timestamp)

def init_app(app):
    app.teardown_appcontext(close_db)
    with app.app_context():
        ensure_doubles_table()
    app.cli.add_command(init_db_command)
    app.cli.add_command(review_submissions_command)
    app.cli.add_command(ingest_channel_command)
    app.cli.add_command(ingest_csv_command)
    app.cli.add_command(export_vods_command)
    app.cli.add_command(ingest_sheet_command)
    app.cli.add_command(export_sheet_command)
    app.cli.add_command(ingest_multi_vod_command)
    app.cli.add_command(ingest_playlist_command)
    app.cli.add_command(extract_vods_v1_command)
    app.cli.add_command(pull_sheet_csv_command)
    app.cli.add_command(push_csv_sheet_command)