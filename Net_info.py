import ipaddress

ip_address = "192.168.110.114"
subnet_mask = "255.255.255.0"


#takes an ip address and subnet mask and returns the network address
network = ipaddress.ip_network(
    f"{ip_address}/{subnet_mask}", strict =False
)

print("Netcheck")
print("--------------------")
print(f"IP Address: {ip_address}")
print(f"Subnet: {network}")
print(f"Network Address: {network.network_address}")
print(f"Broadcast Address: {network.broadcast_address}")
print(f"Number of Usable Hosts: {network.num_addresses - 2}")
