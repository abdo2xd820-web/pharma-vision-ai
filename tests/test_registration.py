import tempfile, unittest
from pathlib import Path
from pharma_vision.app.config import Config
from pharma_vision.app.server import App

class TestRegistration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.app = App(Config(db_path=str(root/"t.db"),
                              storage_dir=str(root/"s")))
    def tearDown(self): self.tmp.cleanup()
    def test_register_login_support(self):
        s, r = self.app.register({"email":"p@x.com","password":"longenough1","name":"P"})
        self.assertEqual(s, 201); self.assertEqual(r["plan"], "free")
        s, _ = self.app.register({"email":"p@x.com","password":"longenough1"})
        self.assertEqual(s, 409)
        s, _ = self.app.register({"email":"bad","password":"longenough1"})
        self.assertEqual(s, 400)
        s, r = self.app.login("p@x.com", "longenough1")
        self.assertEqual(s, 200)
        user = self.app.authenticate(r["token"])
        s, r = self.app.support_ticket(user, {"subject":"help","message":"hi"})
        self.assertEqual(s, 201)
if __name__ == "__main__": unittest.main()
