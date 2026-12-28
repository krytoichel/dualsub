import re
from pathlib import Path
from contextlib import asynccontextmanager

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, HttpUrl


from . import accounts, library, media
from .database import connect


@asynccontextmanager
async def lifespan(app):
    with connect() as db:
        accounts.create_tables(db)
        db.execute('''CREATE TABLE IF NOT EXISTS videos (
            id BIGSERIAL PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            video_url TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )''')
        db.execute('ALTER TABLE videos ADD COLUMN IF NOT EXISTS duration_seconds DOUBLE PRECISION')
        library.create_tables(db)
        db.execute('''CREATE TABLE IF NOT EXISTS subtitles (
            video_id BIGINT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK (kind IN ('original', 'translation')),
            language TEXT NOT NULL,
            content TEXT NOT NULL,
            PRIMARY KEY (video_id, kind)
        )''')
    yield


app = FastAPI(title='DualSub', version='1.0.0', lifespan=lifespan)
app.include_router(accounts.router)
app.include_router(media.router)
app.include_router(library.router)


@app.middleware('http')
async def protect_session(request: Request, call_next):
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        origin = request.headers.get('origin')
        if origin and origin != str(request.base_url).rstrip('/'):
            return Response(status_code=403)
    response = await call_next(request)
    if request.url.path.startswith(('/api/auth/', '/api/me/')):
        response.headers['Cache-Control'] = 'no-store'
    return response


STATIC = Path(__file__).parent / 'static'
app.mount('/static', StaticFiles(directory=STATIC), name='static')


@app.get('/', include_in_schema=False)
@app.get('/favorites', include_in_schema=False)
@app.get('/watch/{video_id}', include_in_schema=False)
def frontend(video_id: int | None = None):
    return FileResponse(STATIC / 'index.html')


class VideoCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200, pattern=r'\S')
    description: str = Field(max_length=5000, pattern=r'\S')
    video_url: HttpUrl


class SubtitlePut(BaseModel):
    language: str = Field(pattern=r'^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$')
    content: str = Field(min_length=1, max_length=1_000_000)


def require_video(db, video_id):
    row = db.execute('SELECT * FROM videos WHERE id = %s', (video_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Video not found')
    return row


def check_kind(kind):
    if kind not in ('original', 'translation'):
        raise HTTPException(422, 'kind must be original or translation')


def validate_vtt(content, duration=None):
    content = content.removeprefix('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    if not re.match(r'^WEBVTT(?:[ \t][^\n]*)?\n\n', content):
        raise HTTPException(422, 'WebVTT must start with WEBVTT and a blank line')
    stamp = r'(?:(\d{2,}):)?([0-5]\d):([0-5]\d)\.(\d{3})'
    cue_count = 0
    for block in re.split(r'\n\s*\n', content.strip())[1:]:
        lines = block.splitlines()
        if lines[0].split(' ', 1)[0] in ('NOTE', 'STYLE', 'REGION'):
            continue
        index = 0 if '-->' in lines[0] else 1
        if len(lines) <= index + 1:
            raise HTTPException(422, 'Each cue needs timestamps and text')
        match = re.fullmatch(stamp + r' --> ' + stamp + r'(?:[ \t]+[^\n]*)?', lines[index])
        if not match:
            raise HTTPException(422, 'Invalid WebVTT timestamp')
        values = match.groups()
        def seconds(parts):
            h, m, s, ms = parts
            return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000
        end = seconds(values[4:])
        if seconds(values[:4]) >= end:
            raise HTTPException(422, 'Cue end must be later than start')
        if duration is not None and end > duration + 0.001:
            raise HTTPException(422, 'Cue exceeds video duration')
        cue_count += 1
    if not cue_count:
        raise HTTPException(422, 'At least one subtitle cue is required')
    return content


@app.get('/health')
def health():
    return {'status': 'ok', 'service': 'DualSub'}


@app.get('/ready')
def ready():
    try:
        with connect() as db:
            db.execute('SELECT 1 FROM videos LIMIT 1')
    except (psycopg.Error, KeyError):
        raise HTTPException(503, 'Database unavailable')
    return {'status': 'ok', 'database': 'ok'}


@app.post('/api/videos', status_code=201, dependencies=[Depends(accounts.admin)])
def create_video(video: VideoCreate):
    with connect() as db:
        return db.execute(
            'INSERT INTO videos (title, description, video_url) VALUES (%s, %s, %s) RETURNING *',
            (video.title.strip(), video.description, str(video.video_url)),
        ).fetchone()


@app.get('/api/videos')
def list_videos(limit: int = 20, offset: int = 0, q: str = ''):
    if not 1 <= limit <= 100 or offset < 0:
        raise HTTPException(422, 'limit must be 1..100 and offset >= 0')
    with connect() as db:
        return db.execute(
            'SELECT * FROM videos WHERE strpos(lower(title), lower(%s)) > 0 ORDER BY id DESC LIMIT %s OFFSET %s',
            (q.strip(), limit, offset),
        ).fetchall()


@app.get('/api/videos/{video_id}')
def get_video(video_id: int):
    with connect() as db:
        video = require_video(db, video_id)
        video['subtitles'] = db.execute(
            'SELECT kind, language FROM subtitles WHERE video_id = %s ORDER BY kind', (video_id,)
        ).fetchall()
        return video


@app.delete('/api/videos/{video_id}', status_code=204, dependencies=[Depends(accounts.admin)])
def delete_video(video_id: int):
    with connect() as db:
        removed = db.execute('DELETE FROM videos WHERE id = %s RETURNING video_url', (video_id,)).fetchone()
        if not removed:
            raise HTTPException(404, 'Video not found')
    media.remove_upload(removed['video_url'])
    return Response(status_code=204)


@app.put('/api/videos/{video_id}/subtitles/{kind}', dependencies=[Depends(accounts.admin)])
def put_subtitles(video_id: int, kind: str, track: SubtitlePut):
    check_kind(kind)
    if track.language.split('-')[0] != {'original': 'en', 'translation': 'ru'}[kind]:
        raise HTTPException(422, 'Выберите язык дорожки')
    with connect() as db:
        video = db.execute('SELECT * FROM videos WHERE id=%s FOR UPDATE', (video_id,)).fetchone()
        if not video:
            raise HTTPException(404, 'Video not found')
        duration = media.duration_for(video)
        if duration is None:
            raise HTTPException(422, 'Для проверки длительности загрузите MP4 через редактор')
        try:
            content = validate_vtt(track.content, duration)
        except HTTPException as error:
            raise HTTPException(422, 'Некорректный файл WebVTT') from error
        db.execute('''INSERT INTO subtitles (video_id, kind, language, content) VALUES (%s, %s, %s, %s)
            ON CONFLICT (video_id, kind) DO UPDATE SET language = EXCLUDED.language, content = EXCLUDED.content''',
            (video_id, kind, track.language, content))
    return {'kind': kind, 'language': track.language}


@app.get('/api/videos/{video_id}/subtitles/{kind}')
def get_subtitles(video_id: int, kind: str):
    check_kind(kind)
    with connect() as db:
        require_video(db, video_id)
        track = db.execute('SELECT content FROM subtitles WHERE video_id = %s AND kind = %s', (video_id, kind)).fetchone()
        if track is None:
            raise HTTPException(404, 'Subtitle track not found')
    return Response(track['content'], media_type='text/vtt')
