"""OBS-0024: the `extras` hook, and ids that must survive YAML as text.

A bare 004254 is an octal number to YAML and loads as 2220.
"""
import sys

import yaml

sys.path.insert(0, r"C:\apps\Git_VSCode\Capella_Tools")
from capella_tools.capellambse_yaml_manager import CapellaYAMLHandler, quoted

assert yaml.safe_load("v: 004254") == {"v": 2220}, "control: YAML no longer misreads this"

for text in ("004254", "yes", 'a "b": {c}, # d', r"C:\new\x", "one\ntwo\ttab",
             "\x7f\x85\u2028\ufeff", "\U0001f600 caf\u00e9", ""):
    line = f"v: {{k: {quoted(text)}}}"
    assert len(line.splitlines()) == 1, repr(line)
    assert yaml.safe_load(line) == {"v": {"k": text}}, repr(line)


class Parser:
    def get_by_id(self, uuid):
        return {"itemId": "004254", "revisionId": "A", "url": "https://x/#/y?uid=1"}


snippet = CapellaYAMLHandler(Parser()).generate_teamcenter_yaml_snippet("u", indent="")
assert yaml.safe_load(snippet) == {"teamcenter item id": "004254", "teamcenter revision id": "A",
                                   "teamcenter url": "https://x/#/y?uid=1"}, snippet


class Handler(CapellaYAMLHandler):
    def _generate_yaml(self, obj):
        if obj != "renders nothing":
            self.yaml_content += f"    - name: {obj}\n      primary_uuid: {obj}\n"


h = Handler()
h.generate_yaml("a")
h.extras = lambda obj: {"plm": {"item_id": "004254"}} if obj != "b" else None
for obj in ("b", "renders nothing", "c"):
    h.generate_yaml(obj)
objects = yaml.safe_load(h.get_yaml_content())["model"]["objects"]
assert objects == [{"name": "a", "primary_uuid": "a"}, {"name": "b", "primary_uuid": "b"},
                   {"name": "c", "primary_uuid": "c", "plm": {"item_id": "004254"}}], objects
print("extras hook and quoting: ok")
