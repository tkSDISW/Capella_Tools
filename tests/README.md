# Tests

```
python tests/run_all.py
```

Standalone scripts, one process each. These cover `capella_tools` itself — the
YAML fabric templates in `capellambse_yaml_manager.py`, where the hazards are
duplicate keys (YAML takes the last and loses the rest silently) and unquoted
scalars (`[M] Foo` parses as a list, `yes` as a boolean).

Tests of what the MCP service does with a model live in
`Capella_Fabric_Generator/tests`.
