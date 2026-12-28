"""HTTP contract checks with an isolated database substitute, no live PostgreSQL."""
from datetime import datetime, timezone
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from dualsub.main import app


VIDEO = {
    'id': 7, 'title': 'First meeting', 'description': 'A short English dialogue.',
    'video_url': 'https://example.org/first-meeting.mp4',
    'created_at': datetime(2026, 12, 1, 10, tzinfo=timezone.utc),
}
VTT = 'WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nПривет!\n'


class InterfaceContractTests(unittest.TestCase):
    def setUp(self):
        # No lifespan: the real database startup is covered by integration tests.
        self.client = TestClient(app)
        self.connection = patch('dualsub.main.connect')
        self.db = self.connection.start().return_value.__enter__.return_value
        self.addCleanup(self.connection.stop)
        self.addCleanup(self.client.close)

    def test_catalogue_success_and_empty_result(self):
        self.db.execute.return_value.fetchall.return_value = [VIDEO.copy()]
        response = self.client.get('/api/videos', params={
            'q': 'MEETING', 'limit': 20, 'offset': 0})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['content-type'], 'application/json')
        expected = dict(VIDEO, created_at='2026-12-01T10:00:00+00:00')
        self.assertEqual(response.json(), [expected])
        self.db.execute.return_value.fetchall.return_value = []
        self.assertEqual(self.client.get('/api/videos?q=absent').json(), [])

    def test_invalid_pagination(self):
        for query in ('limit=0', 'limit=101', 'offset=-1'):
            with self.subTest(query=query):
                response = self.client.get('/api/videos?' + query)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {
                    'detail': 'limit must be 1..100 and offset >= 0'})
        self.assertEqual(self.client.get('/api/videos?limit=abc').status_code, 422)
        self.db.execute.assert_not_called()

    def test_catalogue_minimum_limit(self):
        self.db.execute.return_value.fetchall.return_value = [VIDEO.copy()]

        response = self.client.get('/api/videos?limit=1&offset=0')

        self.assertEqual(response.status_code, 200)
        expected = dict(VIDEO, created_at='2026-12-01T10:00:00+00:00')
        self.assertEqual(response.json(), [expected])

    def test_catalogue_negative_offset(self):
        response = self.client.get('/api/videos?limit=20&offset=-1')

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {
            'detail': 'limit must be 1..100 and offset >= 0'
        })
        self.db.execute.assert_not_called()
    

    def test_video_metadata(self):
        row = MagicMock()
        row.fetchone.return_value = VIDEO.copy()
        tracks = MagicMock()
        tracks.fetchall.return_value = [
            {'kind': 'original', 'language': 'en'},
            {'kind': 'translation', 'language': 'ru'},
        ]
        self.db.execute.side_effect = [row, tracks]
        response = self.client.get('/api/videos/7')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['subtitles'], tracks.fetchall.return_value)
        self.assertEqual(response.json()['video_url'], VIDEO['video_url'])

        self.assertEqual(
            response.json()['description'],
            VIDEO['description']
        )   

        self.assertEqual(
            response.json()['title'],
            VIDEO['title']
        )

    def test_both_tracks_return_vtt(self):
        for kind, text in [('original', VTT.replace('Привет!', 'Hello!')),
                           ('translation', VTT)]:
            with self.subTest(kind=kind):
                video, track = MagicMock(), MagicMock()
                video.fetchone.return_value = VIDEO.copy()
                track.fetchone.return_value = {'content': text}
                self.db.execute.side_effect = [video, track]
                response = self.client.get(f'/api/videos/7/subtitles/{kind}')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers['content-type'], 'text/vtt; charset=utf-8')
                self.assertEqual(response.text, text)

    def test_missing_track_and_video_are_distinct(self):
        video, missing = MagicMock(), MagicMock()
        video.fetchone.return_value = VIDEO.copy()
        missing.fetchone.return_value = None
        self.db.execute.side_effect = [video, missing]
        response = self.client.get('/api/videos/7/subtitles/translation')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {'detail': 'Subtitle track not found'})
        for url in ('/api/videos/999', '/api/videos/999/subtitles/original'):
            self.db.execute.side_effect = [missing]
            response = self.client.get(url)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {'detail': 'Video not found'})

    def test_invalid_track_kind(self):
        response = self.client.get('/api/videos/7/subtitles/english')
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {'detail': 'kind must be original or translation'})
        self.db.execute.assert_not_called()


    def test_video_with_empty_description(self):
        video = VIDEO.copy()
        video['description'] = ''

        row = MagicMock()
        row.fetchone.return_value = video

        tracks = MagicMock()
        tracks.fetchall.return_value = []

        self.db.execute.side_effect = [row, tracks]

        response = self.client.get('/api/videos/7')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['description'], '')
        self.assertEqual(response.json()['title'], VIDEO['title'])