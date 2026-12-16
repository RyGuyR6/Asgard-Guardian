import unittest
import tempfile
import os
from unittest.mock import patch
from twitch import subscriptions, mark, normalize

class TwitchTests(unittest.TestCase):
    def test_state(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{"DATABASE_PATH":os.path.join(d,"test.db")}):
            subscriptions(1,"streamer",2)
            mark(1,"streamer",2,"stream1")
            subscriptions(1,"streamer",3)
            self.assertEqual(subscriptions(1),[("streamer","3","stream1")])
            self.assertEqual(subscriptions(2),[])
            subscriptions(1,"streamer",remove=True)
            self.assertEqual(subscriptions(1),[])
    def test_login(self):
        self.assertEqual(normalize(" RyGuyR6 "),"ryguyr6")
        with self.assertRaises(ValueError):
            normalize("https://twitch.tv/test")
