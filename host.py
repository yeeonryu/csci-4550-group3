from socket import *
import sys
import json
import time
import os
import packet
import log
import dijkstra

NUM_PROBES = 25
DEFAULT_PROBE_INTERVAL = 1.0
RESPONSE_TIMEOUT = 1.0
TOPOLOGY_CHECK_INTERVAL = 0.05

def load_topology():
    with open('topology.json') as f:
        return json.load(f)

def get_attached_router(host_name, config):
    neighbor_port = config[host_name]['neighbor_ports'][0]

    for name, info in config.items():
        if 'table' in info and info['local_port'] == neighbor_port:
            return name

    raise ValueError(f"No router found for {host_name}")

def get_first_hop(graph, source, destination):
    if source == destination:
        return source

    distances, previous = dijkstra.dijkstra(graph, source)
    next_hops = dijkstra.get_next_hops(previous, source)

    return next_hops.get(destination)

def used_expected_path(packet_id, failure_time, source_router,
                       destination_router, source_host, destination_host,
                       forward_port, return_port):

    forward_found = False
    return_found = False

    try:
        with open('log.txt') as f:
            for line in f:
                fields = [field.strip() for field in line.split(',')]

                if len(fields) < 11:
                    continue

                if fields[6] != str(packet_id):
                    continue

                try:
                    timestamp = float(fields[9])
                except ValueError:
                    continue

                if timestamp < failure_time:
                    continue

                if (fields[0] == source_router
                        and fields[1] == 'forward'
                        and fields[2] == source_host
                        and fields[3] == destination_host
                        and fields[4] == 'probe'
                        and fields[7] == str(forward_port)):
                    forward_found = True

                if (fields[0] == destination_router
                        and fields[1] == 'forward'
                        and fields[2] == destination_host
                        and fields[3] == source_host
                        and fields[4] == 'echo'
                        and fields[7] == str(return_port)):
                    return_found = True

                if forward_found and return_found:
                    return True

    except FileNotFoundError:
        return False

    return False

if len(sys.argv) < 4:
    print("Usage: python host.py <configType> <hostName> <action> [otherHostName] [probeInterval]")
    sys.exit(1)

configType = sys.argv[1]
hostName = sys.argv[2]
action = sys.argv[3]

try:
    with open(f'{configType}.json') as f:
        config = json.load(f)
except (FileNotFoundError, json.JSONDecodeError) as e:
    print(f"Configuration error: {e}")
    sys.exit(1)

if hostName not in config:
    print(f"Host '{hostName}' not found in configuration.")
    sys.exit(1)

hostInfo = config[hostName]
port = hostInfo['local_port']
ip = hostInfo['ip']
neighborPort = hostInfo['neighbor_ports'][0]
addressName = hostInfo['address_name']

hostSocket = socket(AF_INET, SOCK_DGRAM)
hostSocket.bind((ip, port))

if action == 'send':
    if len(sys.argv) < 5 or len(sys.argv) > 6:
        print("Usage: python host.py <configType> <hostName> send <otherHostName> [probeInterval]")
        sys.exit(1)

    otherHostName = sys.argv[4]

    if otherHostName not in config:
        print(f"Host '{otherHostName}' not found in configuration.")
        sys.exit(1)

    try:
        probeInterval = float(sys.argv[5]) if len(sys.argv) == 6 else DEFAULT_PROBE_INTERVAL

        if probeInterval <= 0:
            raise ValueError

    except ValueError:
        print("Probe interval must be a positive number.")
        sys.exit(1)

    try:
        sourceRouter = get_attached_router(hostName, config)
        destinationRouter = get_attached_router(otherHostName, config)
        graph = load_topology()

        originalFirstHop = get_first_hop(
            graph, sourceRouter, destinationRouter
        )

        originalReturnHop = get_first_hop(
            graph, destinationRouter, sourceRouter
        )

        if originalFirstHop is None or originalReturnHop is None:
            raise ValueError("No initial route exists between the hosts.")

    except (OSError, ValueError, json.JSONDecodeError) as e:
        print(f"Network configuration error: {e}")
        sys.exit(1)

    failureTime = None
    alternateFirstHop = None
    alternateReturnHop = None
    recoveryTime = None

    sent = 0
    matched = 0
    timeouts = 0

    outstanding = {}
    candidates = {}

    nextSend = time.monotonic()
    lastTopologyCheck = 0

    print(f"Sending probes to {otherHostName}")
    print(f"Probe interval: {probeInterval} seconds")
    print(f"Initial route: {sourceRouter} -> {originalFirstHop}")
    print(f"Sending {NUM_PROBES} probes")

    while sent < NUM_PROBES or outstanding or candidates:
        now = time.monotonic()

        if now - lastTopologyCheck >= TOPOLOGY_CHECK_INTERVAL:
            lastTopologyCheck = now

            try:
                updatedGraph = load_topology()

                if updatedGraph != graph:
                    newFirstHop = get_first_hop(
                        updatedGraph, sourceRouter, destinationRouter
                    )

                    newReturnHop = get_first_hop(
                        updatedGraph, destinationRouter, sourceRouter
                    )

                    if (failureTime is None
                            and originalFirstHop is not None
                            and newFirstHop is not None
                            and newFirstHop != originalFirstHop):

                        failureTime = os.path.getmtime('topology.json')
                        alternateFirstHop = newFirstHop
                        alternateReturnHop = newReturnHop

                        print("Topology change detected.")
                        print(f"Failure injection timestamp: {failureTime:.6f}")
                        print(
                            f"Alternate route: {sourceRouter} -> "
                            f"{alternateFirstHop}"
                        )

                    graph = updatedGraph

            except (OSError, ValueError, json.JSONDecodeError) as e:
                print(f"Topology check error: {e}")

        now = time.monotonic()

        if sent < NUM_PROBES and now >= nextSend:
            probeMsg = packet.make(
                addressName,
                otherHostName,
                'probe',
                packet.HOP_LIMIT,
                sent,
                'SLU CS rules!!!'
            )

            encodedProbeMsg = packet.encode(probeMsg)

            if encodedProbeMsg is None:
                print("Could not encode probe.")
                sys.exit(1)

            sentWall = time.time()

            hostSocket.sendto(encodedProbeMsg, (ip, neighborPort))

            log.write(
                hostName,
                'send',
                probeMsg,
                neighborPort,
                'no issue, probe sent'
            )

            outstanding[sent] = {
                'sent_mono': now,
                'sent_wall': sentWall,
                'eligible': (
                    failureTime is not None
                    and sentWall >= failureTime
                    and alternateFirstHop is not None
                )
            }

            sent += 1
            nextSend += probeInterval

        hostSocket.settimeout(0.05)

        try:
            data, addr = hostSocket.recvfrom(2048)

            decoded = packet.decode(data)

            if decoded is not None:
                packetId = decoded['id']

                if (decoded['type'] == 'echo'
                        and decoded['src'] == otherHostName
                        and decoded['dest'] == addressName
                        and packetId in outstanding):

                    probeInfo = outstanding.pop(packetId)
                    receiveWall = time.time()

                    matched += 1

                    rtt = (
                        time.monotonic() - probeInfo['sent_mono']
                    ) * 1000

                    log.write(
                        hostName,
                        'receive',
                        decoded,
                        neighborPort,
                        f'echo received in {rtt:.3f} ms'
                    )

                    if probeInfo['eligible'] and recoveryTime is None:
                        candidates[packetId] = {
                            'received_wall': receiveWall,
                            'received_mono': time.monotonic(),
                            'packet': decoded
                        }

                else:
                    log.write(
                        hostName,
                        'drop',
                        decoded,
                        None,
                        'unexpected or unmatched packet'
                    )

            else:
                log.write(
                    hostName,
                    'drop',
                    None,
                    None,
                    'invalid packet'
                )

        except timeout:
            pass

        now = time.monotonic()

        for packetId, probeInfo in list(outstanding.items()):
            if now - probeInfo['sent_mono'] >= RESPONSE_TIMEOUT:
                log.write(
                    hostName,
                    'timeout',
                    packet.make(
                        addressName,
                        otherHostName,
                        'probe',
                        packet.HOP_LIMIT,
                        packetId,
                        'SLU CS rules!!!'
                    ),
                    None,
                    'no echo'
                )

                del outstanding[packetId]
                timeouts += 1

        for packetId, candidate in sorted(
                list(candidates.items()),
                key=lambda item: item[1]['received_wall']):

            if used_expected_path(
                packetId,
                failureTime,
                sourceRouter,
                destinationRouter,
                hostName,
                otherHostName,
                config[alternateFirstHop]['local_port'],
                config[alternateReturnHop]['local_port']
                if alternateReturnHop is not None else -1
            ):

                recoveryTime = candidate['received_wall'] - failureTime

                log.write(
                    hostName,
                    'recovery',
                    candidate['packet'],
                    None,
                    f'alternate path recovery in {recoveryTime:.6f} seconds'
                )

                print(
                    f"First successful alternate-path echo: "
                    f"probe {packetId}"
                )

                print(
                    f"Alternate path recovery time: "
                    f"{recoveryTime:.6f} seconds"
                )

                candidates.clear()
                break

            if now - candidate['received_mono'] > 2.0:
                del candidates[packetId]

    print(f"{sent} sent, {matched} matched, {timeouts} timed out")

    if recoveryTime is not None:
        print(f"Measured recovery time: {recoveryTime:.6f} seconds")

    elif failureTime is None:
        print("No alternate-route topology change detected.")

    else:
        print("No successful echo over the verified alternate path was detected.")

elif action == 'listen':
    print(f"Listening for packets on port {port}")

    while True:
        data, addr = hostSocket.recvfrom(2048)
        decoded = packet.decode(data)

        if decoded is None:
            log.write(hostName, 'drop', None, None, 'invalid packet')
            continue

        log.write(
            hostName,
            'receive',
            decoded,
            None,
            'no issue, packet received'
        )

        if decoded['type'] == 'probe' and decoded['dest'] == addressName:
            echoMsg = packet.make(
                addressName,
                decoded['src'],
                'echo',
                packet.HOP_LIMIT,
                decoded['id'],
                decoded['data']
            )

            encodedEchoMsg = packet.encode(echoMsg)

            hostSocket.sendto(encodedEchoMsg, (ip, neighborPort))

            log.write(
                hostName,
                'send',
                echoMsg,
                neighborPort,
                'no issue, echo sent'
            )

else:
    print("Wrong action")
    sys.exit(1)
