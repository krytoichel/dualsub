"""Per-account library. The owner always comes from the authenticated session."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .accounts import current_user
from .database import connect

router = APIRouter(prefix='/api/me')


def create_tables(db):
    db.execute('''CREATE TABLE IF NOT EXISTS library (
        account_id BIGINT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        video_id BIGINT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
        favorite BOOLEAN NOT NULL DEFAULT FALSE,
        position DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (position >= 0),
        PRIMARY KEY (account_id, video_id)
    )''')


class Progress(BaseModel):
    model_config = ConfigDict(extra='forbid')
    position: float = Field(ge=0, allow_inf_nan=False)


@router.get('/favorites')
def favorites(user=Depends(current_user)):
    with connect() as db:
        return db.execute('''SELECT v.id, v.title FROM videos v JOIN library l ON l.video_id=v.id
            WHERE account_id=%s AND favorite ORDER BY v.id DESC''', (user['id'],)).fetchall()


@router.get('/videos/{video_id}')
def state(video_id: int, user=Depends(current_user)):
    with connect() as db:
        row = db.execute('''SELECT COALESCE(favorite, FALSE) AS favorite,
            COALESCE(position, 0) AS position FROM videos v
            LEFT JOIN library l ON l.video_id=v.id AND l.account_id=%s WHERE v.id=%s''',
            (user['id'], video_id)).fetchone()
        if row is None:
            raise HTTPException(404, 'Video not found')
        return row


def update(user, video_id, *, favorite=None, position=None):
    with connect() as db:
        video = db.execute('SELECT duration_seconds FROM videos WHERE id=%s FOR SHARE',
                           (video_id,)).fetchone()
        if not video:
            raise HTTPException(404, 'Video not found')
        if position is not None and video['duration_seconds'] and position > video['duration_seconds'] + 0.1:
            raise HTTPException(422, 'Позиция за пределами видео')
        return db.execute('''INSERT INTO library (account_id, video_id, favorite, position)
            VALUES (%s, %s, COALESCE(%s, FALSE), COALESCE(%s, 0))
            ON CONFLICT (account_id, video_id) DO UPDATE SET
                favorite=COALESCE(%s, library.favorite), position=COALESCE(%s, library.position)
            RETURNING favorite, position''',
            (user['id'], video_id, favorite, position, favorite, position)).fetchone()


@router.put('/favorites/{video_id}')
def add(video_id: int, user=Depends(current_user)):
    return update(user, video_id, favorite=True)


@router.delete('/favorites/{video_id}')
def remove(video_id: int, user=Depends(current_user)):
    return update(user, video_id, favorite=False)


@router.put('/progress/{video_id}')
def progress(video_id: int, data: Progress, user=Depends(current_user)):
    return update(user, video_id, position=data.position)
