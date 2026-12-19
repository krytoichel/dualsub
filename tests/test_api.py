import os
import unittest
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
from dualsub.main import app, validate_vtt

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
        self.assertEqual(client.post('/api/videos', json={'title': ' ', 'video_url': 'bad'}).status_code, 422)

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
    def test_catalogue_and_tracks(self):
        with TestClient(app) as client:
            title = 'Test ' + uuid4().hex
            response = client.post('/api/videos', json={
                'title': title, 'video_url': 'https://example.org/video.mp4'})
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
                self.assertEqual(len(client.get(url).json()['subtitles']), 2)
                self.assertEqual(client.get('/api/videos?limit=0').status_code, 422)
            finally:
                self.assertEqual(client.delete(url).status_code, 204)
            self.assertEqual(client.get(url).status_code, 404)
            self.assertEqual(client.get(url + '/subtitles/original').status_code, 404)


if __name__ == '__main__':
    unittest.main()
