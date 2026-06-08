# Project: YouTube Transcript Scraper

This tool downloads the **text transcript** of YouTube videos and saves them as
Markdown files. It can take a single video, a list of videos, a whole playlist,
or an entire channel.

## ⚠️ Who you're helping

The person using this is **not a programmer**. They drive you (Claude Code) in
plain English. Be proactive and do the work for them:

- **Run commands yourself** — don't hand them a list of commands to type.
- **Explain in plain language** what's happening and what you found.
- If something needs installing, just install it (after a one-line heads-up).
- Default to the **web page** as the way they interact — it's the friendliest.

## How it works (two steps)

1. **Expand** (only for playlists/channels): turns a playlist or channel link
   into a list of individual video links. Uses Playwright (a headless browser).
2. **Fetch**: downloads the transcript for each video into Markdown files.

Single video links skip straight to step 2.

## First-time setup

If `venv/` doesn't exist yet, set up the environment:

```bash
python3 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
./venv/bin/python -m playwright install chromium
```

(On Mac the user can also just double-click `setup.command` — same thing.)

## Starting the web page (preferred)

```bash
./venv/bin/python app.py
```

Then tell the user to open **http://127.0.0.1:5000**, or open it for them. They
paste links, optionally click *Expand*, then *Get transcripts*, and download the
result. The page is self-explanatory.

## Command line (when not using the web page)

`urls.txt` holds the links. Run from the project folder using the venv Python:

```bash
./venv/bin/python scrape.py expand            # playlists/channels -> video list in urls.txt
./venv/bin/python scrape.py expand 2025-01-01 # ...only videos from this date onwards
./venv/bin/python scrape.py fetch             # download transcripts -> output/<timestamp>/
./venv/bin/python scrape.py fetch my-folder   # ...into output/my-folder/
./venv/bin/python scrape.py --help            # full reference of flags
```

After `expand`, edit `urls.txt` to delete unwanted videos before `fetch`.

Useful `fetch` flags: `--friendly` (slower, avoids rate-limits), `--prune`
(remove links from `urls.txt` as they succeed), `--force` (re-download existing),
`--retries N`.

## Where transcripts go

- Web page runs: `output/web/<id>/transcripts/`
- CLI runs: `output/<timestamp>/` (or the folder name you pass)

Each video becomes one `.md` file (title, date, URL, transcript). A `combined.md`
with everything is also written.

## The proxy (optional — only for heavy use)

For a few videos at a time, **no proxy is needed** — it works out of the box.

For whole channels or hundreds of videos, YouTube may temporarily block the
user's home IP. To avoid that, they can add a DataImpulse residential proxy:

1. Sign up at https://dataimpulse.com
2. Copy `.env.example` to `.env`
3. Fill in `DATAIMPULSE_LOGIN`, `DATAIMPULSE_PASSWORD` (from Dashboard →
   Residential Plan → Proxy Access). Host/port are pre-filled.

Once `.env` exists, both the web page and CLI use it automatically. If you see
lots of "transient" failures in a big run, suggest setting this up.

## Common requests and how to handle them

- *"Get me the transcript of <link>"* → make sure setup is done, start the web
  page (or run `scrape.py fetch` with that link in `urls.txt`), give them the file.
- *"Get every video from this channel"* → expand the channel, then fetch. Warn
  it can take a while and suggest the proxy if it's large.
- *"It's failing / getting blocked"* → check whether `.env` exists; if not,
  suggest the proxy. Try `--friendly`. Re-running `fetch` retries only the
  missing ones (existing files are skipped).

## Don't

- Don't commit `.env` (it has secrets — it's gitignored).
- Don't delete anything in `output/` without asking — that's the user's data.
