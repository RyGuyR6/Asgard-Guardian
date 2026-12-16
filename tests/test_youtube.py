import unittest
import tempfile
import os
from unittest.mock import patch
from youtube import watches, seen, parse_feed, channel_id

class YoutubeTests(unittest.TestCase):
    def test_baseline(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{"DATABASE_PATH":os.path.join(d,"test.db")}):
            watches(1,"source",2)
            seen(1,"source",["old"],True)
            self.assertEqual(watches(1),[("source","2",1)])
            self.assertEqual(seen(1,"source"),{"old"})
            self.assertEqual(seen(2,"source"),set())
            watches(1,"source",remove=True)
            self.assertEqual(seen(1,"source"),set())
    def test_feed(self):
        self.assertEqual(parse_feed(b'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015"><entry><yt:videoId>abcdefghijk</yt:videoId><title>Test</title></entry></feed>'),[("abcdefghijk","Test")])
    def test_invalid_channel(self):
        with self.assertRaises(ValueError):
            channel_id("https://example.com")
