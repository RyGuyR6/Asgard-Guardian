import os
import tempfile
import unittest
from unittest.mock import patch
from archive import migration_status

class MigrationStatusTests(unittest.TestCase):
    def test_persistence(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{"DATABASE_PATH":os.path.join(directory,"test.db")}):
            self.assertEqual(migration_status(1,"a"),"not started")
            migration_status(1,"a","archive started")
            self.assertEqual(migration_status(1,"a"),"archive started")
            self.assertEqual(migration_status(2,"a"),"not started")
            migration_status(1,"a","restore completed")
            self.assertEqual(migration_status(1,"a"),"restore completed")
