
from network.discovery import discover_devices
import json

print("NETCHECK HOME - DEVICE DISCOVERY")
print("=" * 40)

results = discover_devices()

print(json.dumps(results, indent=4))

