import unittest
from patchnotes import Links
class PatchTests(unittest.TestCase):
    def test_links(self):
        p=Links("league")
        p.feed('<a href="/en-us/news/game-updates/patch-26-24-notes/?x=1">patch</a><a href="https://evil.example/en-us/news/game-updates/patch-26-24-notes/">bad</a>')
        self.assertEqual(p.urls,["https://www.leagueoflegends.com/en-us/news/game-updates/patch-26-24-notes/"])
