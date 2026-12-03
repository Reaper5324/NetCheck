from network.diagnostics import run_diagnostics
import json

results = run_diagnostics()

print("\nNETCHECK CONNECTIVITY REPORT")
print("=" * 35)

print(json.dumps(results, indent=4))