import os
import unittest
from uuid import uuid4
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from fastapi.testclient import TestClient
from dualsub.main import app, validate_vtt, connect

VTT = 'WEBVTT\n\n00:00.000 --> 00:02.000\nHello!\n'


class ValidationTests(unittest.TestCase):
    def test_valid_and_normalized_track(self):
        self.assertEqual(validate_vtt('\ufeff' + VTT.replace('\n', '\r\n')), VTT)

    def test_invalid_tracks(self):
        for value in ('hello', 'WEBVTT\n\n', VTT.replace('00:02.000', '00:00.000'),
                      VTT.replace('00:02.000', '00:99.000'), VTT.replace('Hello!\n', '')):
            with self.subTest(value=value), self.assertRaises(HTTPException):
                validate_vtt(value)

    def test_health_and_request_validation(self):
        client = TestClient(app)
        self.assertEqual(client.get('/health').json(), {'status': 'ok', 'service': 'DualSub'})
        self.assertEqual(client.post('/api/videos', json={'title': ' ', 'video_url': 'bad'}).status_code, 401)
        self.assertEqual(client.post('/api/admin/videos').status_code, 401)
        self.assertEqual(client.delete('/api/videos/1').status_code, 401)
        self.assertEqual(client.put('/api/videos/1/subtitles/original', json={}).status_code, 401)

    def test_registration_validation(self):
        client = TestClient(app)
        for email, password in [('', 'StudyVideo42'), ('anna@', 'StudyVideo42'), ('anna@example.com', '123')]:
            response = client.post('/api/auth/register', json=dict(email=email, password=password))
            self.assertEqual(response.status_code, 422)
        self.assertEqual(client.post('/api/auth/register', json={
            'email': 'anna@example.com', 'password': 'StudyVideo42', 'is_admin': True}).status_code, 422)

    def test_frontend_and_assets(self):
        client = TestClient(app)
        for url in ['/', '/watch/1', '/static/app.js', '/static/style.css',
                    '/static/vendor/artplayer.js', '/static/vendor/ARTPLAYER-LICENSE.txt']:
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 200)
        self.assertIn('text/html', client.get('/').headers['content-type'])
        media = client.get('/static/demo/sync-check.mp4', headers={'Range': 'bytes=0-99'})
        self.assertEqual(media.status_code, 206)
        self.assertEqual(len(media.content), 100)


@unittest.skipUnless(os.getenv('DATABASE_URL'), 'Requires a dedicated PostgreSQL database')
class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.credentials = {'email': uuid4().hex + '@example.com', 'password': uuid4().hex}
        self.addCleanup(self.remove_user)

    def remove_user(self):
        with connect() as db:
            db.execute('DELETE FROM accounts WHERE email=%s', (self.credentials['email'],))

    def register(self, client, admin=False):
        response = client.post('/api/auth/register', json=self.credentials)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(client.get('/api/auth/me').status_code, 401)
        with connect() as db:
            row = db.execute('SELECT * FROM accounts WHERE email=%s', (self.credentials['email'],)).fetchone()
            self.assertFalse(row['is_admin'])
            self.assertTrue(row['password_hash'].startswith('$argon2id$'))
            if admin:
                db.execute('UPDATE accounts SET is_admin=TRUE WHERE id=%s', (row['id'],))

    def login(self, client):
        result = client.post('/api/auth/login', json=self.credentials)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn('HttpOnly', result.headers['set-cookie'])

    def test_session_and_permissions(self):
        with TestClient(app) as client:
            self.register(client)
            duplicate = dict(self.credentials, email=self.credentials['email'].upper())
            self.assertEqual(client.post('/api/auth/register', json=duplicate).status_code, 409)
            invalid = dict(self.credentials, password='Incorrect')
            self.assertEqual(client.post('/api/auth/login', json=invalid).status_code, 401)
            self.assertEqual(client.get('/api/auth/me').status_code, 401)
            self.login(client)
            self.assertEqual(client.post('/api/admin/videos').status_code, 403)
            self.assertEqual(client.put('/api/admin/videos/1').status_code, 403)
            self.assertEqual(client.delete('/api/videos/1').status_code, 403)
            old = client.cookies.get('dualsub_session')
            self.assertEqual(client.post('/api/auth/logout').status_code, 204)
            self.assertEqual(client.get('/api/auth/me').status_code, 401)
            replay = {'Cookie': 'dualsub_session=' + old}
            self.assertEqual(client.get('/api/auth/me', headers=replay).status_code, 401)
            self.login(client)
            self.assertEqual(client.get('/api/auth/me').json()['email'], self.credentials['email'])

    def test_admin_upload_and_edit(self):
        import av
        import io
        buf = io.BytesIO()
        with av.open(buf, 'w', format='mp4') as output:
            video = output.add_stream('libx264', rate=1)
            video.width = video.height = 64
            audio = output.add_stream('aac', rate=48000)
            frame = av.VideoFrame(64, 64, 'yuv420p')
            sound = av.AudioFrame(format='fltp', layout='stereo', samples=1024)
            sound.sample_rate = 48000
            for plane in list(frame.planes) + list(sound.planes):
                plane.update(bytes(plane.buffer_size))
            for stream, item in [(video, frame), (audio, sound)]:
                output.mux(stream.encode(item))
                output.mux(stream.encode())
        with TemporaryDirectory() as tmp, patch('dualsub.media.MEDIA', Path(tmp)), TestClient(app) as client:
            self.register(client, admin=True)
            self.login(client)
            endpoint = '/api/admin/videos'
            fields = dict(title=uuid4().hex, description='Описание')
            files = {'file': ('clip.mp4', buf.getvalue(), 'video/mp4')}
            self.assertEqual(client.post(endpoint, data=fields).status_code, 422)
            self.assertEqual(client.post(endpoint, files=files, data=dict(fields, title=' ')).status_code, 422)
            invalid = {'file': ('bad.mp4', b'invalid')}
            self.assertEqual(client.post(endpoint, data=fields, files=invalid).status_code, 422)
            self.assertFalse(list(Path(tmp).iterdir()))
            result = client.post(endpoint, data=fields, files=files)
            self.assertEqual(result.status_code, 201, result.text)
            row = result.json()
            url = '/api/videos/' + str(row['id'])
            edit = endpoint + '/' + str(row['id'])
            try:
                self.assertGreater(row['duration_seconds'], 0)
                self.assertEqual(client.get(row['video_url'], headers={'Range': 'bytes=0-9'}).status_code, 206)
                self.assertEqual(client.put(edit, data=dict(fields, description=' ')).status_code, 422)
                self.assertEqual(client.put(edit, data=fields, files=invalid).status_code, 422)
                self.assertEqual(client.get(url).json()['description'], fields['description'])
                fields['description'] = 'Новое описание'
                changed = client.put(edit, data=fields).json()
                self.assertEqual(changed['video_url'], row['video_url'])
                self.assertEqual(changed['id'], row['id'])
                rows = client.get('/api/videos', params={'q': fields['title']}).json()
                self.assertEqual([r['description'] for r in rows], [fields['description']])
                replaced = client.put(edit, files=files, data=fields).json()
                self.assertNotEqual(replaced['video_url'], row['video_url'])
                self.assertEqual(client.get(row['video_url']).status_code, 404)
                self.assertEqual(TestClient(app).get(replaced['video_url']).status_code, 401)
            finally:
                client.delete(url)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_personal_library(self):
        with TestClient(app) as client:
            self.register(client)
            self.login(client)
            with connect() as db:
                row = db.execute("""INSERT INTO videos (title, video_url, duration_seconds)
                    VALUES ('Demo', '/demo', 16) RETURNING id""").fetchone()
            video_id = row['id']
            state = f'/api/me/videos/{video_id}'
            favorites = '/api/me/favorites'
            item = f'{favorites}/{video_id}'
            progress = f'/api/me/progress/{video_id}'
            other = {'email': uuid4().hex + '@example.com', 'password': uuid4().hex}
            try:
                self.assertEqual(client.get(state).json(), {'position': 0, 'favorite': False})
                for _ in range(2):
                    self.assertTrue(client.put(item).json()['favorite'])
                self.assertEqual(len(client.get(favorites).json()), 1)
                self.assertEqual(client.put(progress, json={'position': 5.25}).status_code, 200)
                for value in [-1, 17]:
                    self.assertEqual(client.put(progress, json={'position': value}).status_code, 422)
                client.post('/api/auth/logout')
                for url in (favorites, state):
                    self.assertEqual(client.get(url).status_code, 401)
                self.assertEqual(client.put(item).status_code, 401)
                self.assertEqual(client.put(progress, json={'position': 0}).status_code, 401)
                self.assertEqual(client.post('/api/auth/register', json=other).status_code, 201)
                self.assertEqual(client.post('/api/auth/login', json=other).status_code, 200)
                self.assertEqual(client.get(favorites).json(), [])
                self.assertEqual(client.get(state).json()['position'], 0)
                client.delete(item)
                client.put(progress, json={'position': 2})
                client.post('/api/auth/logout')
                self.login(client)
                self.assertEqual(client.get(state).json(), {'position': 5.25, 'favorite': True})
                self.assertEqual(client.get(favorites).json()[0]['id'], video_id)
                self.assertEqual(client.delete(item).json(), {'position': 5.25, 'favorite': False})
                self.assertEqual(client.get(favorites).json(), [])
            finally:
                with connect() as db:
                    db.execute('DELETE FROM videos WHERE id=%s', (video_id,))
                    db.execute('DELETE FROM accounts WHERE email=%s', (other['email'],))

    def test_catalogue_and_tracks(self):
        with TestClient(app) as client:
            self.register(client, admin=True)
            self.login(client)
            self.assertEqual(client.post('/api/videos', json={'title': ' ', 'video_url': 'bad'}).status_code, 422)
            title = 'Test ' + uuid4().hex
            response = client.post('/api/videos', json={
                'title': title, 'description': 'Test video', 'video_url': 'http://localhost:8000/static/demo/sync-check.mp4'})
            self.assertEqual(response.status_code, 201)
            video_id = response.json()['id']
            url = f'/api/videos/{video_id}'
            try:
                self.assertEqual(client.get('/ready').status_code, 200)
                rows = client.get('/api/videos', params={'q': title.upper()}).json()
                self.assertEqual([row['id'] for row in rows], [video_id])
                self.assertEqual(client.get('/api/videos', params={'q': uuid4().hex}).json(), [])
                self.assertEqual(client.get('/api/videos', params={'q': "' OR 1=1 --"}).json(), [])
                self.assertEqual(client.get(url).status_code, 200)
                self.assertEqual(client.get(url + '/subtitles/original').status_code, 404)
                for kind, language in [('original', 'en'), ('translation', 'ru')]:
                    track_url = url + '/subtitles/' + kind
                    self.assertEqual(client.put(track_url, json={'language': language, 'content': VTT}).status_code, 200)
                    self.assertEqual(client.get(track_url).text, VTT)
                    self.assertIn('text/vtt', client.get(track_url).headers['content-type'])
                    self.assertEqual(client.put(track_url, json={'language': language, 'content': 'invalid'}).status_code, 422)
                    outside = VTT.replace('00:02.000', '00:17.000')
                    self.assertEqual(client.put(track_url, json={'language': language, 'content': outside}).status_code, 422)
                    self.assertEqual(client.get(track_url).text, VTT)
                changed = VTT.replace('Hello!', 'Привет!')
                self.assertEqual(client.put(track_url, json={'language': 'ru', 'content': changed}).status_code, 200)
                self.assertEqual(client.get(track_url).text, changed)
                self.assertEqual(client.get(url + '/subtitles/original').text, VTT)
                self.assertEqual(len(client.get(url).json()['subtitles']), 2)
                self.assertEqual(client.get('/api/videos?limit=0').status_code, 422)
            finally:
                self.assertEqual(client.delete(url).status_code, 204)
            self.assertEqual(client.get(url).status_code, 404)
            self.assertEqual(client.get(url + '/subtitles/original').status_code, 404)


if __name__ == '__main__':
    unittest.main()
