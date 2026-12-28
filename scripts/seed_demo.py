"""Add an idempotent local sync demo. Run inside the app container."""
from pathlib import Path
from dualsub.main import connect, validate_vtt

TITLE = 'DualSub — проверка двойных субтитров'
URL = 'http://localhost:8000/static/demo/sync-check.mp4'


def main():
    assets = Path(__file__).resolve().parents[1] / 'src' / 'dualsub' / 'static' / 'demo'
    with connect() as db:
        db.execute('SELECT pg_advisory_xact_lock(2048, 2026)')
        row = db.execute('SELECT id FROM videos WHERE video_url = %s', (URL,)).fetchone()
        if row:
            video_id = row['id']
        else:
            video_id = db.execute(
                'INSERT INTO videos (title, description, video_url, duration_seconds) VALUES (%s, %s, %s, 16) RETURNING id',
                (TITLE, 'Технический ролик без речи: проверка двух дорожек, паузы и перемотки. '
                 'На 8–9 секунде субтитров нет. Изображение создано генератором FFmpeg testsrc2.', URL),
            ).fetchone()['id']
        for kind, language in [('original', 'en'), ('translation', 'ru')]:
            content = validate_vtt((assets / f'{kind}.vtt').read_text(encoding='utf-8'))
            db.execute('''INSERT INTO subtitles (video_id, kind, language, content)
                VALUES (%s, %s, %s, %s) ON CONFLICT (video_id, kind)
                DO UPDATE SET language = EXCLUDED.language, content = EXCLUDED.content''',
                (video_id, kind, language, content))
    print(f'Demo ready: http://localhost:8000/watch/{video_id}')


if __name__ == '__main__':
    main()
