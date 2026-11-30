from socket import *
import sys
import json
import packet
import random
import log
import threading
import dijkstra

if len(sys.argv) != 3 and len(sys.argv) != 4:
    print("Usage: python router.py <configType> <routerName> [static|dijkstra]")
    sys.exit(1)

configType = sys.argv[1]
routerName = sys.argv[2]

if len(sys.argv) == 4:
    mode = sys.argv[3]
else:
    mode = 'static'

if mode not in ['static', 'dijkstra']:
    print("not valid mode")
    sys.exit(1)

try:
    with open(f'{configType}.json') as f:
        config = json.load(f)
except FileNotFoundError:
    print(f"Error: Configuration file '{configType}.json' not found.")
    sys.exit(1)
except json.JSONDecodeError:
    print(f"Error: Configuration file '{configType}.json' contains invalid JSON.")
    sys.exit(1)

if routerName not in config:
    print(f"Error: Router '{routerName}' not found in configuration.")
    sys.exit(1)

routerInfo = config[routerName]

if 'table' not in routerInfo:
    print(f"Error: Forwarding table missing for '{routerName}'.")
    sys.exit(1)

if not isinstance(routerInfo['table'], dict):
    print(f"Error: Invalid forwarding table for '{routerName}'.")
    sys.exit(1)

if 'neighbor_ports' not in routerInfo:
    print(f"Error: Neighbor ports missing for '{routerName}'.")
    sys.exit(1)

if not isinstance(routerInfo['neighbor_ports'], list):
    print(f"Error: Invalid neighbor ports for '{routerName}'.")
    sys.exit(1)

def load_topology():
    with open('topology.json') as f:
        return json.load(f)

def get_neighbor_ports(graph):
    neighbors = []

    for name, info in config.items():
        if 'table' not in info and routerInfo['local_port'] in info['neighbor_ports']:
            neighbors.extend(info['neighbor_ports'])

    for neighbor in graph[routerName]:
        for name, info in config.items():
            if info.get('address_name') == neighbor:
                neighbors.append(info['local_port'])

    return list(dict.fromkeys(neighbors))

def calculate_table(graph):
    distances, previous = dijkstra.dijkstra(graph, routerName)
    nextRouters = dijkstra.get_next_hops(previous, routerName)

    newTable = {}

    for name, info in config.items():
        if 'table' in info:
            continue

        hostNeighbor = info['neighbor_ports'][0]
        destinationRouter = None

        for other, otherInfo in config.items():
            if 'table' in otherInfo and otherInfo['local_port'] == hostNeighbor:
                destinationRouter = other
                break

        if destinationRouter is None:
            continue

        if destinationRouter == routerName:
            newTable[name] = info['local_port']
        else:
            nextRouter = nextRouters.get(destinationRouter)

            if nextRouter is not None:
                newTable[name] = config[nextRouter]['local_port']

    return newTable

try:
    graph = load_topology()
    dijkstra.dijkstra(graph, routerName)
except (FileNotFoundError, json.JSONDecodeError, ValueError) as e:
    print(f"Error loading topology: {e}")
    sys.exit(1)

routerInfo['neighbor_ports'] = get_neighbor_ports(graph)

if mode == 'dijkstra':
    routerInfo['table'] = calculate_table(graph)

for destination, nextHop in routerInfo['table'].items():
    if nextHop not in routerInfo['neighbor_ports']:
        print(f"Error: Invalid next hop {nextHop} for destination '{destination}'")
        sys.exit(1)

print(f"{routerName} forwarding table: {routerInfo['table']}")
print(f"{routerName} neighbors: {routerInfo['neighbor_ports']}")

lossRate = routerInfo.get('loss_rate', 0.0)
seed = routerInfo.get('seed', 1)
lossNextHop = routerInfo.get('next_hop', None)
dropId = routerInfo.get('drop_id', None)
delayMs = routerInfo.get('delay_ms', 0)

randomSeed = random.Random(seed)

port = routerInfo['local_port']
ip = routerInfo['ip']

routerSocket = socket(AF_INET, SOCK_DGRAM)
routerSocket.bind((ip, port))
routerSocket.settimeout(0.5)

print(f"Server ready for receiving on port {port}")

while True:
    try:
        message, address = routerSocket.recvfrom(2048)
    except timeout:
        message = None

    try:
        updatedGraph = load_topology()

        if updatedGraph != graph:
            dijkstra.dijkstra(updatedGraph, routerName)

            graph = updatedGraph
            routerInfo['neighbor_ports'] = get_neighbor_ports(graph)
            routerInfo['table'] = calculate_table(graph)

            log.write(
                routerName,
                'route_update',
                None,
                None,
                f"topology changed; forwarding table recalculated: {routerInfo['table']}"
            )

            print(f"{routerName} topology updated")
            print(f"{routerName} forwarding table: {routerInfo['table']}")
            print(f"{routerName} neighbors: {routerInfo['neighbor_ports']}")

    except (OSError, json.JSONDecodeError, ValueError) as e:
        print(f"{routerName} topology update error: {e}")

    if message is None:
        continue

    decoded = packet.decode(message)

    if not packet.validate(decoded):
        log.write(routerName, 'drop', None, None, 'invalid packet')
        continue

    decoded['hopLimit'] -= 1
    dest = decoded['dest']

    if decoded['hopLimit'] < 1:
        log.write(routerName, 'drop', decoded, None, 'hop limit passed')
        continue

    if dest not in routerInfo['table']:
        log.write(routerName, 'drop', decoded, None, 'destination not in forwarding table')
        continue

    nextHop = routerInfo['table'][dest]

    if nextHop not in routerInfo['neighbor_ports']:
        log.write(routerName, 'drop', decoded, nextHop, 'not a neighbor port')
        continue

    if nextHop == lossNextHop:
        if dropId is not None and decoded['id'] == dropId:
            log.write(routerName, 'drop', decoded, nextHop, 'drop is forced')
            continue

        if randomSeed.random() < lossRate:
            log.write(routerName, 'drop', decoded, nextHop, 'drop because of loss rate triggered')
            continue

    encoded = packet.encode(decoded)

    if nextHop == lossNextHop and delayMs > 0:
        t = threading.Timer(
            delayMs / 1000,
            routerSocket.sendto,
            args=[encoded, (ip, nextHop)]
        )
        t.start()
        log.write(routerName, 'delay', decoded, nextHop, f'delayed for {delayMs} ms')
        continue

    routerSocket.sendto(encoded, (ip, nextHop))
    log.write(routerName, 'forward', decoded, nextHop, 'no issue with forward')
