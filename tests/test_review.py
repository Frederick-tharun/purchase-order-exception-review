import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from review import Cases, Retriever
from server import create_server


class CaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.cases = Cases(Path(self.temp.name) / "test.sqlite3")
        self.retriever = Retriever("keyword")

    def tearDown(self):
        self.temp.cleanup()

    def create(self, q):
        return self.cases.create(q, self.retriever.recommend(q))

    def test_price_citation_and_reviewer(self):
        case = self.create("Invoice PO unit price variance")
        self.assertEqual(case["recommendation"]["evidence"][0]["id"], "AP-01")
        result = self.cases.review(case["id"], "buyer", "approve", "Comparing source documents.")
        self.assertEqual(result["status"], "approved")
        self.assertEqual(len(result["events"]), 1)
        with self.assertRaises(ValueError):
            self.cases.review(case["id"], "controller", "approve", "Already terminal.")

    def test_restricted_dual_review(self):
        case = self.create("Supplier bank beneficiary account change")
        self.assertEqual(case["recommendation"]["evidence"][0]["id"], "VM-04")
        self.assertEqual(case["recommendation"]["min_approvals"], 2)
        cid = case["id"]
        self.assertEqual(self.cases.review(cid, "buyer", "approve", "Verified by call.")["status"], "pending")
        with self.assertRaises(ValueError):
            self.cases.review(cid, "buyer", "approve", "Cannot act twice.")
        result = self.cases.review(cid, "controller", "approve", "Independent check.")
        self.assertEqual(result["status"], "approved")
        self.assertEqual(len(result["events"]), 2)
        self.assertEqual(Cases(self.cases.path).get(cid)["status"], "approved")

    def test_abstain_has_no_citation_and_cannot_approve(self):
        case = self.create("Payroll and overtime")
        self.assertEqual(case["status"], "abstained")
        self.assertFalse(case["recommendation"]["evidence"])
        with self.assertRaises(ValueError):
            self.cases.review(case["id"], "buyer", "approve", "No evidence.")

    def test_weak_in_input_abstains(self):
        self.assertEqual(self.retriever.recommend("something changed")["status"], "abstained")

    def test_rejection_closes_case_and_logs_note(self):
        case = self.create("Invoice PO unit price variance")
        with self.assertRaises(ValueError):
            self.cases.review(case["id"], "buyer", "reject", "")
        result = self.cases.review(case["id"], "buyer", "reject", "Need the signed PO.")
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["events"][0]["note"], "Need the signed PO.")

    def test_validation(self):
        for bad in [None,""," ","a"*401]:
            with self.assertRaises(ValueError):
                self.retriever.recommend(bad)

    def test_http_entry_point(self):
        srv = create_server("127.0.0.1", 0, self.retriever, self.cases)
        th = threading.Thread(target=srv.serve_forever)
        th.start()
        base = f"http://127.0.0.1:{srv.server_port}"
        try:
            self.assertIn(b"Exception Review", urlopen(base).read())
            req = Request(base+"/api/cases",json.dumps({"query":"Invoice PO unit price variance"}).encode(),
                          {"Content-Type":"application/json"})
            with urlopen(req) as r:
                self.assertEqual(r.status, 201)
                c = json.load(r)
            self.assertEqual(json.load(urlopen(base+"/api/cases"))["cases"][0]["id"],c["id"])
            bad = Request(base+"/api/cases", b"nope", {"Content-Type":"text/plain"})
            with self.assertRaises(HTTPError) as err:
                urlopen(bad)
            self.assertEqual(err.exception.code, 415)
        finally:
            srv.shutdown()
            srv.server_close()
            th.join()


if __name__ == "__main__":
    unittest.main()
