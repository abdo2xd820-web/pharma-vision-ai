import sys, unittest
sys.path.insert(0,"src")
from pharma_vision.app.eda_lead import eda_lead_evidence
class T(unittest.TestCase):
    def test_lead_labelled_unverified(self):
        e=eda_lead_evidence("Candicure sup",{"candicure"})
        self.assertTrue(e["eda_scrape_lead"]); self.assertFalse(e["eda_official_verified"])
if __name__=="__main__": unittest.main()
