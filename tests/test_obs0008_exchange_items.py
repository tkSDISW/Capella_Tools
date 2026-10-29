"""OBS-0008: exchange items must appear inside the exchange that carries them.

The bug was not a missing template section -- the section existed, guarded on
`exchanges_items` while the render context supplies `exchange_items`. Jinja
treats an undefined name as falsy, so the block was skipped silently: no
error, no warning, just an absent field. The same typo sat in four templates.

The visible symptom was that an ExchangeItem appeared as a separate top-level
object in the fabric while nothing in the exchange referenced it, which led
OBS-0019 to conclude "none of the 28 functional exchanges have an allocated
ExchangeItem" -- a conclusion drawn from a rendering gap rather than the model.

The templates are Python string literals inside the module, so this test pulls
them out and renders them directly with a context shaped like the real one at
capellambse_yaml_manager.py:2649.
"""
import re
import sys
from pathlib import Path

import yaml
# These templates now use the yaml_safe filter, which only the manager
# Environment knows about -- a bare jinja2.Template cannot render them.
# capella_tools is ALSO installed in site-packages, a different copy from the
# working tree. Without this the import silently tests the installed one while
# the templates below are read from the working tree -- two different files.
sys.path.insert(0, r"C:\apps\Git_VSCode\Capella_Tools")
from capella_tools.capellambse_yaml_manager import _ENV

SRC = Path(r"C:\apps\Git_VSCode\Capella_Tools\capella_tools\capellambse_yaml_manager.py")
src = SRC.read_text(encoding="utf-8")


def extract(name):
    """Pull a `<name> = \"\"\"...\"\"\"` template literal out of the module."""
    m = re.search(name + r' = """(.*?)"""', src, re.DOTALL)
    assert m, f"{name} not found"
    return m.group(1)


EI = [{"name": "Gas", "uuid": "7d91f20b-80c0-41d2-a85c-a145141b4b25"}]

CASES = [
    # template name, context key used by that template's loop
    ("function_exchange_template", "exchange_items"),
    ("component_exchange_template", "exchange_items"),
    ("interaction_template", "exchange_items"),
    ("communication_mean_template", "allocated_exchange_items"),
]

for tname, key in CASES:
    ctx = {
        "name": "Compressed Charge Air",
        "type": "FunctionalExchange",
        "uuid": "277e1e50-69c4-4935-b6d6-7a29a68b3164",
        "description": "",
        "source_function": "Compressor",
        "source_function_uuid": "src-uuid",
        "target_function": "Charge Air Cooler",
        "target_function_uuid": "tgt-uuid",
        key: EI,
    }
    out = _ENV.from_string(extract(tname)).render(**ctx)
    assert "allocated exchange items:" in out, (
        f"{tname}: the exchange-items block did not render -- this is the OBS-0008 bug\n{out}")
    assert "Gas" in out and EI[0]["uuid"] in out, f"{tname}: item name/uuid missing\n{out}"
    print(f"{tname:32} renders its exchange items")

# The rendered fragment has to be valid YAML, and the items must land INSIDE
# the exchange rather than beside it -- "appears in the output somewhere" is
# exactly the condition that already held before the fix.
out = _ENV.from_string(extract("function_exchange_template")).render(
    name="Compressed Charge Air", type="FunctionalExchange",
    uuid="277e1e50-69c4-4935-b6d6-7a29a68b3164", description="",
    source_function="Compressor", source_function_uuid="src-uuid",
    target_function="Charge Air Cooler", target_function_uuid="tgt-uuid",
    exchange_items=EI,
)
parsed = yaml.safe_load(out)
assert isinstance(parsed, list) and len(parsed) == 1, f"expected one object, got {parsed}"
obj = parsed[0]
assert obj["name"] == "Compressed Charge Air"
items = obj.get("allocated exchange items")
assert items, f"exchange items are not nested under the exchange: {obj}"
assert items[0]["name"] == "Gas"
assert items[0]["ref_uuid"] == EI[0]["uuid"]
print("nested correctly:                valid YAML, items inside the exchange object")

# An exchange with no items must not emit an empty key -- the guard still has
# to guard.
out = _ENV.from_string(extract("function_exchange_template")).render(
    name="Bare", type="FunctionalExchange", uuid="u", description="",
    source_function="a", source_function_uuid="au",
    target_function="b", target_function_uuid="bu",
    exchange_items=[],
)
assert "allocated exchange items:" not in out, f"empty list should emit nothing:\n{out}"
parsed = yaml.safe_load(out)
assert "allocated exchange items" not in parsed[0]
print("empty case:                      no stray key emitted")

# And the old misspelling must be gone everywhere, not just where it was found.
assert "exchanges_items" not in src, "the misspelled guard is still present somewhere"
print("typo audit:                      no `exchanges_items` left in the module")

print("\nALL OBS-0008 CHECKS PASSED")
