from network.interface import get_network_info
import json

network = get_network_info()

print(json.dumps(network, indent=4))