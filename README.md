# YouTube Transcript Scraper

Get the **text transcript** of any YouTube video, playlist, or whole channel —
saved as tidy text files you can read, search, or paste into anything.

There are two easy ways to use it. Pick whichever suits you.

---

## Option A — Just ask Claude Code (easiest)

If you have **Claude Code**, you don't need to read the rest of this.

1. Open this folder in Claude Code.
2. Say what you want, for example:
   > "Set this up and start the web page."
   >
   > "Get me the transcript for https://youtu.be/… "
   >
   > "Download every video from https://www.youtube.com/@someone/videos"

Claude will install what's needed and do it for you.

---

## Option B — Use the web page yourself (Mac)

1. **Double-click `setup.command`** — installs everything (one time, a few minutes).
   - If macOS says it "can't be opened", right-click it → **Open** → **Open**.
2. **Double-click `start.command`** — your browser opens to a simple page.
3. Paste your YouTube links, and:
   - Just video links? Click **Get transcripts**.
   - A playlist or channel? Click **Expand** first, trim the list, then **Get transcripts**.
4. Click **Download all** to save the transcripts.

Leave the small black window open while you work; close it when you're done.

---

## What you get

Each video becomes a Markdown (`.md`) text file with the title, date, link, and
full transcript — plus a `combined.md` containing all of them together.

```
# Video Title

Date: 2025-09-28
URL: https://www.youtube.com/watch?v=ID

Transcript:
...
```

Web-page downloads land wherever your browser saves files. Command-line runs
save into the `output/` folder.

---

## Doing a LOT of videos? (optional proxy)

For a handful of videos this works with no setup. But if you grab **whole
channels or hundreds of videos**, YouTube may briefly block your home internet
connection. To avoid that, add a proxy:

1. Sign up at [dataimpulse.com](https://dataimpulse.com).
2. Copy the file `.env.example` to `.env`.
3. Put your `DATAIMPULSE_LOGIN` and `DATAIMPULSE_PASSWORD` in it
   (Dashboard → Residential Plan → Proxy Access). The rest is pre-filled.

That's it — it's used automatically from then on. (Or just ask Claude Code:
*"set up the DataImpulse proxy."*)

---

## For the command line (optional)

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

Put links in `urls.txt`, then:

```bash
python scrape.py expand     # playlists/channels -> a video list in urls.txt (then prune it)
python scrape.py fetch      # download transcripts into output/<timestamp>/
python scrape.py --help     # all options
```

The scraper is safe to re-run: it skips videos it already saved, so a second
`fetch` only picks up the ones that were missing or failed.
