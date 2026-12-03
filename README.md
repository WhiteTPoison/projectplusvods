# Project+ VODs

This is a simple website for collecting and searching Project+ VODs. It is based on [vods2](https://github.com/akbiggs/vods2), the Rivals of Aether 2 VOD site by akbiggs.

If you only wish to contribute VODs to our database via the Google Sheet, you can skip the following instructions and instead apply for access [here](https://docs.google.com/spreadsheets/d/1kKvNCndcfb4ePEtqtyjCbqHNPnTq1kxkUaZtPF1YOAM/edit?gid=1869225218#gid=1869225218).

## Developer instructions

These are instructions for running the site locally.

### Set up your developer environment

These instructions support Windows (PowerShell) and Unix.

You only need to do this once.

1. [Install Python 3.10+](https://www.python.org/downloads/).
2. Clone the repository:

    ```sh
    git clone https://github.com/WhiteTPoison/projectplusvods
    ```

3. Enter the directory.

    ```sh
    cd projectplusvods
    ```

4. Create a virtual environment in the project directory:

    ```sh
    python3 -m venv .venv
    ```

5. Activate your virtual environment. On Windows (PowerShell):

    ```sh
    .venv\Scripts\activate.ps1
    ```

    On Unix:

    ```sh
    chmod +x .venv/bin/activate && source .venv/bin/activate
    ```

6. Install dependencies.

    ```sh
    pip install -r requirements.txt
    ```

7. Initialize the database. Type "confirm" when the script asks you to.

    ```sh
    python3 -m flask init-db
    ```

### Running the site locally

To see your changes locally:

1. Activate your virtual environment. On Windows (PowerShell):

    ```sh
    .venv\Scripts\activate.ps1
    ```

    On Unix:

    ```sh
    .venv/bin/activate
    ```

2. Run the site in debug mode. This allows you to refresh and see your changes.

    ```
    python3 -m flask run --debug
    ```

3. Go to http://localhost:5000 to see the site.

### Adding VODs

Manually adding VODs can be done in two ways:

1. From a CSV file
2. From a Google Sheet

_A Google Sheet is recommended but instructions for both are provided below._

#### VOD data format

The Google Sheet and CSV files use the same columns, one row per match:

| URL | Player 1 | Character 1 | Player 2 | Character 2 | Event Name | Round (Optional) | Date (YYYY-MM-DD) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `https://www.youtube.com/watch?v=...` | Player A | Fox, Falco | Player B | Marth | Example Event | Grand Finals | 2026-11-07 |

**Multiple characters per player:** when a player used more than one character in a set, list all of them in that player's character cell, separated by commas (e.g. `Fox, Falco`). A slash (`Fox/Falco`) also works.

- Characters are shown as icons side by side, in the order they are listed.
- Searching for any of a player's characters finds the match.
- `Mr. Game & Watch` is a single character: `&` is not a separator.
- Common short forms (`Falcon`, `ZSS`, `D3`, `ICs`, ...) are accepted (see `CHAR_ALIASES` in `db.py`); unknown names are skipped. Use `Random` when a character is unknown.
- In the database, the first character is stored in `c1_id`/`c2_id` and the rest in `c1_extra_ids`/`c2_extra_ids`. `export-sheet` and `export-csv` write them back out as `Character, Character`.

#### Doubles

Doubles sets go in a second worksheet of the same Google Sheet, named `doubles`, and are shown on the site's **Doubles** tab. One row per set:

| URL | Team 1 Player 1 | Characters (Optional) | Team 1 Player 2 | Characters (Optional) | Team 2 Player 1 | Characters (Optional) | Team 2 Player 2 | Characters (Optional) | Event Name | Round (Optional) | Date (YYYY-MM-DD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `https://www.youtube.com/watch?v=...` | Player A | Fox | Player B | Marth, Sheik | Player C | | Player D | | Example Event | Grand Finals | 2026-11-07 |

- Each character cell belongs to the player to its left and works like a singles character cell (several characters, short forms).
- Leave a character cell empty when it isn't known: doubles VOD titles usually don't name characters. Empty cells show no icon. `Random` means the player actually picked Random.
- The URL, the four players and the event are required. Rows missing one are skipped and counted as malformed.
- Team colors from VOD titles aren't recorded.
- `ingest-sheet` (and the admin page) import both worksheets. If the spreadsheet has no `doubles` worksheet, doubles are left as they are.
- In the database, doubles are in their own table, `doubles_vod`: team 1 is `p1_id`/`p2_id`, team 2 is `p3_id`/`p4_id`, and `cN_ids` holds player N's characters as comma-separated IDs (NULL when unknown). The table is created automatically when the site starts, so existing databases don't need `init-db`.
- `export-sheet`, `export-csv` and the YouTube ingest commands are singles-only.

#### Adding VODs from a CSV file

```sh
python3 -m flask ingest-csv
```

This defaults to `data/vods.csv` however you can customize the path to the CSV file with an additional argument.

```sh
python3 -m flask ingest-csv directory/file.csv
```

### Adding VODs to and from a Google Sheet

Using a Google Sheet is recommended over a CSV file because it allows contributors to update VOD data without needing to commit changes to a git tracked file or create pull requests. However the setup is longer.

If you only wish to contribute VODs to our database via the Google Sheet, you can skip the following instructions and instead apply for access [here](https://docs.google.com/spreadsheets/d/1kKvNCndcfb4ePEtqtyjCbqHNPnTq1kxkUaZtPF1YOAM/edit?gid=1869225218#gid=1869225218).

---

#### 1. Create a Google Cloud project

You must enable the Google Sheets API:

https://developers.google.com/workspace/guides/create-project

---

#### 2. Create a service account and download credentials

- Create a service account in your Google Cloud project
- Generate a **JSON key file**
- Download it and place it in the top-level `projectplusvods` directory

The file must be named:

```txt
google_service_account.json
```

#### 3. Share your Google Sheet with the service account

- Open your Google Sheet
- Click Share
- Add the email within the `client_email` field as an editor.

Without this step, the application will not be able to access the sheet.

#### 4. Configuration for the Google Sheet

Open `utils/authenticate_google_sheet.py` and set the following variables:

```python
sheet_id = 'YOUR_SHEET_ID'
worksheet_name = 'YOUR_WORKSHEET_NAME'
```

You can find the sheet ID in the URL:

`https://docs.google.com/spreadsheets/d/<SHEET_ID>/edit`

You can find the worksheet name at the bottom of the Google Sheet.

For example our Google Sheet's URL is `https://docs.google.com/spreadsheets/d/1kKvNCndcfb4ePEtqtyjCbqHNPnTq1kxkUaZtPF1YOAM` and the worksheet name is `vods`.

```python
sheet_id = '1kKvNCndcfb4ePEtqtyjCbqHNPnTq1kxkUaZtPF1YOAM'
worksheet_name = 'vods'
```

#### 5. Importing and exporting VODs with the Google Sheet

To import VODs from the Google Sheet, run:

```sh
python3 -m flask ingest-sheet
```

To export VODs to the Google Sheet from the local database, run:

```sh
python3 -m flask export-sheet
```

On production, new updates are typically pulled to and from the Google Sheet by running the same commands, or from the site's admin page (see below).

`ingest-sheet` imports both the `vods` and the `doubles` worksheet, and only adds rows whose URL isn't in the database yet. To rebuild the singles and doubles tables from the sheet, so that rows edited or deleted on the sheet are updated or removed too, run:

```sh
python3 -m flask ingest-sheet --replace
```

### Admin page

Admins can refresh the VODs table from the Google Sheet at `/admin`, without a shell on the server. An **Admin** tab appears in the navbar once you are signed in as an admin.

Admins sign in with Google. Anyone can sign in, but only accounts the VODs sheet is shared with as an **editor** (or owner) become admins. Edit access through a Google Group, a whole domain or "anyone with the link" doesn't count: share the sheet with the person's Google account email. Access is checked again on every refresh, so removing someone from the sheet also removes their admin access.

Setup (needs the Google Sheet setup above first):

1. In the Google Cloud project of the service account, enable the **Google Drive API**. The site uses it, with the service account, to read who the sheet is shared with.
2. In the same project, configure the OAuth consent screen (External, with only the `openid` and `email` scopes; these don't need Google verification), then create an **OAuth client ID** of type **Web application**.
3. Add these as authorized redirect URIs on the client:
    - `https://<your-domain>/auth/callback`
    - `http://localhost:5000/auth/callback` (for local development)
4. Download the client's JSON and save it in the top-level `projectplusvods` directory as `google_oauth_client.json`.
5. Optionally set the `FLASK_SECRET_KEY` environment variable, which signs the session cookie. If it isn't set, a random key is generated on first run and kept in a `flask_secret_key` file.

Both files are git-ignored.

### Adding VODs from a YouTube channel

You will need to
[get a YouTube API key](https://developers.google.com/youtube/v3/getting-started)
and put it in a `youtube_api_key` file in the top-level `projectplusvods` folder. Note
that there is no file extension on `youtube_api_key`.

You can add VODs from a YouTube channel to the database using the following
command:

```sh
python3 -m flask ingest-channel <channel_id> '<search_query>' '<video_title_format>'
```

where:

- `channel_id` is the YouTube channel ID. I get the ID using [this website](https://www.streamweasels.com/%20tools/youtube-channel-id-and-%20user-id-convertor/).
    - The channel IDs for the websites I pull from are stored in [`data/channel_ids.txt`](data/channel_ids.txt).
- `search_query` is an optional query to reduce what videos get queried from the channel. For example if you are trying to get VODs that have the word "Blah" in the title, you can type `'"Blah"'`.
- `video_title_format` describes the format of the video title (where the event name, the player names, and the character names are).
    - `%P1`: Where the first player name goes.
    - `%P2`: Where the second player name goes.
    - `%C1`: Where the first player's character(s) goes.
    - `%C2`: Where the second player's character(s) goes.
    - `%E`: (optional) The event name.
    - `%R`: (optional) The round name.
    - `%V`: (optional) Some versus text, for example "vs", "VS", "vs.".
    - `%PP`: (optional) Some reference to Project+, for example "P+", "Project+", "Project Plus", "PPlus".

For example, if a channel titles its videos like "Pico Plus #16 P+ - Player A (Falco) vs Player B (Marth) - Grand Finals", the corresponding command would be:

```sh
python3 -m flask ingest-channel <channel_id> '""' '%E %PP - %P1 (%C1) %V %P2 (%C2) - %R'
```

If you only want VODs from Pico Plus #16, the command would be:

```sh
python3 -m flask ingest-channel <channel_id> '"Pico Plus #16"' '%E %PP - %P1 (%C1) %V %P2 (%C2) - %R'
```

### Adding VODs from a YouTube playlist

You can add VODs from a YouTube playlist to the database using the following
command:

```sh
python3 -m flask ingest-playlist "playlist_url" '<event_name>' '<video_title_format>'
```

where:

- `playlist_url` is the url of the playlist you wish to add.
- `event_name` is the name of the event or tournament name you wish to add.
- `video_title_format` describes the format of the video title (where the event name, the player names, and the character names are).
    - `%P1`: Where the first player name goes.
    - `%P2`: Where the second player name goes.
    - `%C1`: Where the first player's character(s) goes.
    - `%C2`: Where the second player's character(s) goes.
    - `%E`: (optional) The event name.
    - `%R`: (optional) The round name.
    - `%V`: (optional) Some versus text, for example "vs", "VS", "vs.".
    - `%PP`: (optional) Some reference to Project+, for example "P+", "Project+", "Project Plus", "PPlus".

For example, if a playlist for "Blacklisted 9" has video titles like:

> Player A ( Falco ) vs Player B ( Marth ) - [ Pools ]

The corresponding command would be:

```sh
python3 -m flask ingest-playlist "<playlist_url>" "Blacklisted 9" "%P1 ( %C1 ) %V %P2 ( %C2 ) - [ %R ]"
```

### Adding VODs automatically from a large VOD (experimental)

Sometimes large VODs are uploaded without timestamps for matches. We try to
support these vods by analyzing the video for matches automatically.

This currently requires Google's genai library to use Gemini's video analysis.

```sh
python3 -m pip install -q -U google-genai==1.32.0
```

You also need to
[get a Gemini API key](https://aistudio.google.com/apikey)
and put it in a `gemini_api_key` file in the top-level `projectplusvods` folder. Note
that there is no file extension on `gemini_api_key`.

You can then ingest a large VOD using:

```sh
python3 -m flask extract-vods "<youtube_url>" "<event_name>"
```

For example for Wasteland Warriors #22:

```sh
python3 -m flask extract-vods "https://www.youtube.com/watch?v=gWtNu_6hoDY" "Wasteland Warriors #22"
```

### Exporting VODs list

After verifying the new VODs you can export them to either a CSV file or a Google Sheet, or both.

#### Exporting VODs to a CSV file

```sh
python3 -m flask export-csv
```

On the production site to get the new VODs, changes are pulled to
`data/vods.csv` and then the CSV is ingested with:

```sh
python3 -m flask ingest-csv
```

#### Exporting VODs to a Google Sheet

```sh
python3 -m flask export-sheet
```

On the production site to get the new Vods, I run:

```sh
python3 -m flask ingest-sheet
```

### Hosting

I use [PythonAnywhere](https://www.pythonanywhere.com) to host the site.
