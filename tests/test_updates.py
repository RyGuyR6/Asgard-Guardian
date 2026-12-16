import unittest
from updates import plan,code
class UpdateTests(unittest.TestCase):
    def test_empty_layout(self):
        actions,conflicts=plan([])
        self.assertFalse(conflicts)
        self.assertTrue(any(n=="change-log" and private for _,n,_,private in actions))
        self.assertNotEqual(code(1,actions,conflicts,[]),code(2,actions,conflicts,[]))
