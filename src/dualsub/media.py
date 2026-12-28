import os
from pathlib import Path
from uuid import uuid4
from urllib.parse import unquote, urlsplit

import av
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .accounts import admin, current_user
from .database import connect

router = APIRouter()
MEDIA = Path(os.getenv('MEDIA_DIR', 'media'))
REQUIRED = 'Заполните обязательные поля'
INVALID = 'Выберите видео MP4 с кодеками H.264 и AAC'
PREFIX = '/api/media/'


def duration_for(video):
    if video['duration_seconds'] is not None:
        return video['duration_seconds']
    # Legacy local URLs can be inspected without making an outbound request.
    url = urlsplit(video['video_url'])
    if url.hostname in ('localhost', '127.0.0.1') and url.path.startswith('/static/'):
        root = Path(__file__).parent / 'static'
        path = (root / unquote(url.path[8:])).resolve()
        if path.is_relative_to(root) and path.is_file() and path.suffix.lower() == '.mp4':
            with av.open(str(path), mode='r') as movie:
                if movie.duration:
                    return movie.duration / av.time_base
    return None


def prepare_mp4(source, path):
    try:
        header = source.read(12)
        source.seek(0)
        if header[4:8] != b'ftyp' or header[8:12] == b'qt  ':
            raise HTTPException(422, INVALID)
        with av.open(source, mode='r', format='mov') as movie:
            if (not movie.streams.video or not movie.streams.audio
                    or movie.streams.video[0].codec_context.name != 'h264'
                    or movie.streams.audio[0].codec_context.name != 'aac'
                    or not movie.duration or movie.duration <= 0):
                raise HTTPException(422, INVALID)
            # Move the MP4 index to the beginning for progressive playback.
            with av.open(str(path), 'w', options={'movflags': '+faststart'}) as output:
                streams = (movie.streams.video[0], movie.streams.audio[0])
                mapping = {s.index: output.add_stream_from_template(s) for s in streams}
                for packet in movie.demux(*streams):
                    if packet.dts is not None:
                        packet.stream = mapping[packet.stream.index]
                        output.mux(packet)
        with av.open(str(path)) as saved:
            if (not saved.streams.audio or not saved.streams.video or not saved.duration
                    or next(saved.decode(video=0), None) is None):
                raise HTTPException(422, INVALID)
            return saved.duration / av.time_base
    except av.error.FFmpegError:
        raise HTTPException(422, INVALID)


def save(title, description, file, video_id=None):
    title, description = title.strip(), description.strip()
    if not title or not description or (video_id is None and not file):
        raise HTTPException(422, REQUIRED)
    if len(title) > 200 or len(description) > 5000:
        raise HTTPException(422, 'Максимум 200 символов в названии и 5000 в описании')
    path = None
    old_url = None
    try:
        if file:
            MEDIA.mkdir(exist_ok=True, parents=True)
            path = MEDIA / (uuid4().hex + '.mp4')
            duration = prepare_mp4(file.file, path)
            url = PREFIX + path.name
        with connect() as db:
            if video_id is None:
                row = db.execute('''INSERT INTO videos (title, description, video_url, duration_seconds)
                    VALUES (%s,%s,%s,%s) RETURNING *''', (title, description, url, duration)).fetchone()
            else:
                old = db.execute('SELECT * FROM videos WHERE id = %s FOR UPDATE', (video_id,)).fetchone()
                if not old:
                    raise HTTPException(404, 'Video not found')
                if file:
                    old_url = old['video_url']
                else:
                    url, duration = old['video_url'], old['duration_seconds']
                row = db.execute('''UPDATE videos SET title=%s, description=%s,
                    video_url=%s, duration_seconds=%s WHERE id=%s RETURNING *''',
                    (title, description, url, duration, video_id)).fetchone()
    except Exception:
        if path:
            path.unlink(missing_ok=True)
        raise
    remove_upload(old_url)
    return row


def remove_upload(url):
    if url and url.startswith(PREFIX) and url == PREFIX + Path(url).name:
        (MEDIA / Path(url).name).unlink(missing_ok=True)


@router.post('/api/admin/videos', status_code=201, dependencies=[Depends(admin)])
def upload_video(title: str = Form(''), description: str = Form(''), file: UploadFile | None = File(None)):
    return save(title, description, file)


@router.put('/api/admin/videos/{video_id}', dependencies=[Depends(admin)])
def edit_video(video_id: int, title: str = Form(''), description: str = Form(''),
               file: UploadFile | None = File(None)):
    return save(title, description, file, video_id)


@router.get('/api/media/{name}', dependencies=[Depends(current_user)])
def play(name: str):
    path = MEDIA / name
    if not name.endswith('.mp4') or Path(name).name != name or not path.is_file():
        raise HTTPException(404, 'Video not found')
    return FileResponse(path, media_type='video/mp4', headers={'Cache-Control': 'private', 'Vary': 'Cookie'})
