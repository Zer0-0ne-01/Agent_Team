import io,json,tempfile,unittest,urllib.error
from pathlib import Path
from unittest.mock import patch
from network_reviewer.groq_client import GroqClient, APIError,read_local_key,ENDPOINT
from benchmark.live import run_live
from benchmark.mutations import MUTATIONS,fixture
from benchmark.acceptance import run_checks

KEY="gsk_test_fixture_not_real"
def response(content=None,finish="stop"):
    content=content if content is not None else {"status":"approved","issues":[]}
    return json.dumps({"choices":[{"finish_reason":finish,"message":{"content":json.dumps(content)}}],
                       "usage":{"prompt_tokens":12,"completion_tokens":4,"total_tokens":16}}).encode()

class Reply(io.BytesIO):
    status=200

class Transport:
    def __init__(self,*responses): self.responses=list(responses); self.requests=[]
    def open(self,req,timeout):
        self.requests.append(req)
        action=self.responses.pop(0)
        if isinstance(action,Exception): raise action
        return Reply(action)

def client(*responses):
    return GroqClient(KEY,opener=Transport(*responses),min_interval=0,sleep=lambda _:None)

class GroqTests(unittest.TestCase):
    def test_request_and_telemetry(self):
        c=client(response()); self.assertTrue(c.healthcheck()["ok"])
        self.assertEqual(c.opener.requests[0].full_url,ENDPOINT)
        data=json.loads(c.opener.requests[0].data)
        self.assertTrue(data["response_format"]["json_schema"]["strict"])
        self.assertEqual(c.stats[0]["usage"]["total_tokens"],16)
        self.assertNotIn(KEY,repr(c)); self.assertNotIn(KEY,json.dumps(c.stats))
    def test_auth_no_retry(self):
        c=client(urllib.error.HTTPError(ENDPOINT,401,"unauthorized",{},None))
        with self.assertRaisesRegex(APIError,"authentication_or_permission"): c.healthcheck()
        self.assertEqual(len(c.stats),1)
    def test_429_then_ok(self):
        c=client(urllib.error.HTTPError(ENDPOINT,429,"limit",{"Retry-After":"1"},None),response())
        self.assertTrue(c.healthcheck()["ok"])
        self.assertEqual(len(c.stats),2)
    def test_error_on_incomplete(self):
        c=client(response(finish="length"))
        with self.assertRaisesRegex(APIError,"incomplete_response"): c.healthcheck()
    def test_schema_invalid(self):
        c=client(response({"status":"fake","issues":[]}))
        with self.assertRaisesRegex(APIError,"malformed_response"): c.healthcheck()
    def test_network_retry(self):
        c=client(urllib.error.URLError("offline"),response())
        self.assertTrue(c.healthcheck()["ok"]); self.assertEqual(len(c.stats),2)
    def test_budget(self):
        c=client(response()); c.max_requests=1; c.healthcheck()
        with self.assertRaisesRegex(APIError,"budget"): c.healthcheck()
    def test_secret_load_local(self):
        with tempfile.TemporaryDirectory() as d,patch.dict("os.environ",{},clear=True):
            f=Path(d)/".env"; f.write_text("GROQ_API_KEY="+KEY)
            self.assertEqual(read_local_key(f),KEY)
    def test_all_mutations_detected(self):
        for name in MUTATIONS:
            with self.subTest(name=name):
                obj,_,_=fixture(name)
                self.assertIn(name,[x.name for x in run_checks(obj) if not x.passed])
    def test_mock_live_workflow_complete(self):
        c=client(*[response() for _ in range(15)])
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_live(d,c),0)
            s=json.loads((Path(d)/"summary.json").read_text())
            self.assertEqual(s["independent_pass"],15)
            self.assertEqual(s["llm_completed"],15)
            self.assertFalse(s["production_approval"])
    def test_partial_live_failure(self):
        c=client(urllib.error.HTTPError(ENDPOINT,401,"unauthorized",{},None))
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_live(d,c),1)
            s=json.loads((Path(d)/"summary.json").read_text())
            self.assertEqual(s["llm_completed"],0)
            self.assertEqual(s["completed_tasks"],1)
