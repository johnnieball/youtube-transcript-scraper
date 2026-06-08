#!/usr/bin/env python3
"""
Local web UI for the YouTube Transcript Scraper.

Paste YouTube links in the browser, optionally expand playlists/channels into
individual videos, then fetch transcripts and download them — no terminal and
no text-file editing required.

This is a thin wrapper around scrape.py: every job shells out to the same
`python scrape.py expand|fetch` commands the CLI uses, so the behaviour is
identical. Run it with:

    python app.py

then open http://127.0.0.1:5000 in your browser. (The start.command helper
does both for you.)
"""

import io
import os
import sys
import uuid
import zipfile
import threading
import subprocess
from pathlib import Path

from flask import (
    Flask, request, jsonify, send_file, render_template, abort,
)

BASE_DIR = Path(__file__).resolve().parent
WEB_RUNS_DIR = BASE_DIR / 'output' / 'web'
WEB_RUNS_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)

# job_id -> dict(state, mode, log[list[str]], expanded_text, files[list[str]],
#                output_dir, returncode)
JOBS = {}
JOBS_LOCK = threading.Lock()


def _new_job(mode):
    job_id = uuid.uuid4().hex[:12]
    with JOBS_LOCK:
        JOBS[job_id] = {
            'state': 'running',
            'mode': mode,
            'log': [],
            'expanded_text': None,
            'files': [],
            'output_dir': None,
            'returncode': None,
        }
    return job_id


def _append_log(job_id, line):
    with JOBS_LOCK:
        JOBS[job_id]['log'].append(line.rstrip('\n'))


def _run_subprocess(job_id, cmd, env):
    """Run a scrape.py command, streaming its output into the job log."""
    full_env = os.environ.copy()
    full_env.update(env)
    full_env['PYTHONIOENCODING'] = 'utf-8'
    full_env['PYTHONUNBUFFERED'] = '1'
    proc = subprocess.Popen(
        cmd,
        cwd=str(BASE_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding='utf-8',
        errors='replace',
        bufsize=1,
        env=full_env,
    )
    for line in proc.stdout:
        _append_log(job_id, line)
    proc.wait()
    return proc.returncode


def _run_expand(job_id, urls_text, date_filter):
    run_dir = WEB_RUNS_DIR / job_id
    run_dir.mkdir(parents=True, exist_ok=True)
    urls_file = run_dir / 'urls.txt'
    urls_file.write_text(urls_text, encoding='utf-8')

    cmd = [sys.executable, 'scrape.py', 'expand']
    if date_filter:
        cmd.append(date_filter)

    try:
        rc = _run_subprocess(job_id, cmd, {'URLS_FILE': str(urls_file)})
        expanded = urls_file.read_text(encoding='utf-8')
        with JOBS_LOCK:
            JOBS[job_id]['returncode'] = rc
            JOBS[job_id]['expanded_text'] = expanded
            JOBS[job_id]['state'] = 'done' if rc == 0 else 'error'
    except Exception as e:  # noqa: BLE001 - surface any failure to the UI
        _append_log(job_id, f"❌ Error: {e}")
        with JOBS_LOCK:
            JOBS[job_id]['state'] = 'error'


def _run_fetch(job_id, urls_text):
    run_dir = WEB_RUNS_DIR / job_id
    run_dir.mkdir(parents=True, exist_ok=True)
    urls_file = run_dir / 'urls.txt'
    urls_file.write_text(urls_text, encoding='utf-8')
    out_dir = run_dir / 'transcripts'

    cmd = [sys.executable, 'scrape.py', 'fetch', str(out_dir)]

    try:
        rc = _run_subprocess(job_id, cmd, {'URLS_FILE': str(urls_file)})
        files = []
        if out_dir.exists():
            files = sorted(f.name for f in out_dir.glob('*.md'))
        with JOBS_LOCK:
            JOBS[job_id]['returncode'] = rc
            JOBS[job_id]['output_dir'] = str(out_dir)
            JOBS[job_id]['files'] = files
            # rc == 2 means "some transient failures" — still a usable result.
            JOBS[job_id]['state'] = 'done' if files else 'error'
    except Exception as e:  # noqa: BLE001
        _append_log(job_id, f"❌ Error: {e}")
        with JOBS_LOCK:
            JOBS[job_id]['state'] = 'error'


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/run', methods=['POST'])
def api_run():
    data = request.get_json(force=True, silent=True) or {}
    mode = data.get('mode')
    urls_text = (data.get('urls') or '').strip()
    date_filter = (data.get('date_filter') or '').strip() or None

    if mode not in ('expand', 'fetch'):
        return jsonify({'error': 'mode must be "expand" or "fetch"'}), 400
    if not urls_text:
        return jsonify({'error': 'Please paste at least one YouTube URL.'}), 400

    job_id = _new_job(mode)
    if mode == 'expand':
        target = _run_expand
        args = (job_id, urls_text, date_filter)
    else:
        target = _run_fetch
        args = (job_id, urls_text)

    threading.Thread(target=target, args=args, daemon=True).start()
    return jsonify({'job_id': job_id})


@app.route('/api/status/<job_id>')
def api_status(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return jsonify({'error': 'unknown job'}), 404
        return jsonify({
            'state': job['state'],
            'mode': job['mode'],
            'log': job['log'],
            'expanded_text': job['expanded_text'],
            'files': job['files'],
            'returncode': job['returncode'],
        })


@app.route('/api/download/<job_id>.zip')
def api_download_zip(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job or not job.get('output_dir'):
        abort(404)
    out_dir = Path(job['output_dir'])
    if not out_dir.exists():
        abort(404)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(out_dir.glob('*.md')):
            zf.write(f, arcname=f.name)
    buf.seek(0)
    return send_file(
        buf, mimetype='application/zip', as_attachment=True,
        download_name='transcripts.zip',
    )


@app.route('/api/download/<job_id>/<path:filename>')
def api_download_file(job_id, filename):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job or not job.get('output_dir'):
        abort(404)
    out_dir = Path(job['output_dir'])
    # Guard against path traversal — only serve plain .md files in this run.
    safe = out_dir / Path(filename).name
    if not safe.exists() or safe.suffix != '.md':
        abort(404)
    return send_file(safe, mimetype='text/markdown',
                     as_attachment=True, download_name=safe.name)


def main():
    port = int(os.environ.get('PORT', '5000'))
    print("=" * 60)
    print("  YouTube Transcript Scraper — web UI")
    print(f"  Open your browser at:  http://127.0.0.1:{port}")
    print("  Press Ctrl+C here to stop.")
    print("=" * 60)
    # Threaded so long jobs don't block the status polling.
    app.run(host='127.0.0.1', port=port, threaded=True)


if __name__ == '__main__':
    main()
