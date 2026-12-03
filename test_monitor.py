
from database.db import init_db, get_recent_results
from monitoring.monitor import run_once

import json

init_db()

print("Running NetCheck monitoring cycle...\n")

results = run_once()

print(json.dumps(results, indent=4))

print("\nDATABASE RECORDS")
print("=" * 30)

records = get_recent_results(10)

for record in records:
    print(
        record["timestamp"],
        record["check_type"],
        record["status"],
        record["latency_ms"]
    )
