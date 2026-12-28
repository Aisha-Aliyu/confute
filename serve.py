import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent / "tests"))
import fake_model
test = (Path(__file__).parent / "examples/click_3030.py").read_text()
class Model(fake_model.FakeModel):
    def __init__(self, script):
        fake_model.ThreadingHTTPServer.__init__(self, ("127.0.0.1", 8765), fake_model._Handler)
        self.script, self.tokens, self.requests, self.headers = script, 100, [], []
Model([fake_model.use("prove", claim="A command called from another one gets Sentinel.UNSET.", path="src/click/core.py", line=100, rule_path="src/click/core.py", rule_line=100, test=test, prediction="Sentinel.UNSET"), fake_model.say("Done.")]).serve_forever()
