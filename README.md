# csci-4550-group3
Git repository for group 3's final project for CSCI 4550

Only dependency is Python3

| Device | Virtual address | UDP port |
|---|---|---|
| Host1 | `hostOne` | 1111 |
| Host2 | `hostTwo` | 2222 |
| RouterA | `routerA` | 3333 |
| RouterB | `routerB` | 4444 |
| RouterC | `routerC` | 5555 |
| RouterD | `routerD` | 6666 |

Config files are
- `configUp.json`: upper path, A -> B -> D
- `configLow.json`: lower path, A -> C -> D
- `configLoop.json`: forwarding loop between A and B for hop-limit test

In config:
- `ip`, `local_port`: the actual UDP endpoint
- `address_name`: the virtual address
- `neighbor_ports`: the ports this device is allowed to send to
- `table` (for routers): virtual destination -> next hop port

Topology files (for the extension) are
- `topology.json`: link costs used by Dijkstra mode. A-B 1, B-D 1, A-C 2, C-D 2, so the best path from A to D is through B (cost 2) and the alternate is through C (cost 4)
- `topologyFail.json`: same as `topology.json` but with the A-B link removed in both directions

## Packet format
Every packet is UTF-8 JSON with these fields, and the max size is 1200 bytes.
- `src`: the virtual address of the sending host
- `dest`: the virtual address of the destination host
- `type`: `probe` or `echo`
- `hopLimit`: how many more routers the packet can pass through (starts at 8)
- `id`: the probe number, and an echo uses the same id as its probe
- `data`: the payload, `"SLU CS rules!!!"`

For example, probe id 0 from hostOne to hostTwo is
`{"src": "hostOne", "dest": "hostTwo", "type": "probe", "hopLimit": 8, "id": 0, "data": "SLU CS rules!!!"}`

## Running the network
Run each process in its own terminal, in order of the 4 routers, then the listening host, then the sending host.

### Running a router
`python3 router.py [configType] [routerName] [mode](*optional)`
- configType: `configUp`, `configLow`, or `configLoop`
- routerName: `routerA`, `routerB`, `routerC`, or `routerD`
- mode: `static` or `dijkstra` (`static` if it isn't given)

Say you want to run for routerA with upper path, then the command would be `python3 router.py configUp routerA`

Say you want to run the same router with Dijkstra, then the command would be `python3 router.py configUp routerA dijkstra`

### Running a host
`python3 host.py [configType] [hostName] [action] [otherHostName](*only when action is send) [interval](*optional, only when action is send)`
- configType: `configUp`, `configLow`, or `configLoop`
- hostName: `hostOne`, `hostTwo`
- action: `send` or `listen`
- otherHostName: `hostOne`, `hostTwo` (host other than the `hostName` chosen)
- interval: seconds between probes, `1.0` if it isn't given

Say you want to run for hostOne with upper path to send, then the command would be `python3 host.py configUp hostOne send hostTwo`

Say you want to send a probe every 0.5 s (what we used for the demo and the extension tests), then the command would be `python3 host.py configUp hostOne send hostTwo 0.5`

The sending host sends 25 probes and waits up to 1.0 s for each echo. If no echo comes back in time, it logs a timeout.

To tag a run, put `RUN_ID=<name>` in front of every process command, e.g. `RUN_ID=test1 python3 router.py configUp routerA dijkstra`

## Hop limit rule
- Hosts send every packet with a hop limit of 8
- Each router subtracts 1 from the hop limit. If the result is smaller than 1, the router drops the packet. If that's not the case, it forwards the packet with the new hop limit.
- Thus, on the upper path a probe leaves hostOne with 8 and reaches hostTwo with 5 since A, B, and D each subtract 1
- With configLoop a probe bounces between A and B until B drops it, and then the sender times out

## Forwarding
For every packet, the router looks up `dest` in its table to get the next hop port, then sends to that port. The router drops the packet and logs the reason. Reasons could be if the packet is not valid (`invalid packet`), the hop limit runs out (`hop limit passed`), the destination is not in the table (`destination not in forwarding table`), or the next hop is not a neighbor (`not a neighbor port`).

In `static` mode, the table comes from the config file and never changes.
In `dijkstra` mode, the router computes its table from the link costs in `topology.json` with Dijkstra's algorithm. Every router reads `topology.json` again on each pass of its loop (the socket timeout is 0.2 s), so if a link changes, the table is recomputed within about 0.2 s and the router logs a `route_update` line. The sending host checks the file every 0.05 s.

## Link failure
To fail the A-B link during a run, run this from the project folder:
`cp topologyFail.json topology.json`
To restore it:
`git checkout topology.json`
When a link is removed, the router no longer treats the other end as a neighbor, so anything sent to it is dropped with `not a neighbor port`.
- In `static` mode, routerA's table still points to 4444 after the cut, so every probe after the cut is dropped and the sender times out.
- In `dijkstra` mode, routerA recomputes its table and its next hop for hostTwo changes to 5555, so probes go A -> C -> D instead.

## Loss and delay
Loss and delay are set only on the link from routerA to the port in `next_hop` (routerB, 4444, in `configUp`). They apply to every packet type going over that link.
- `seed`: random seed for the loss, so that a run can be reproduced
- `loss_rate`: chance of dropping each packet, e.g. `0.05` for 5% (`drop because of loss rate triggered`)
- `drop_id`: drop the packet with this id, to force one drop (`drop is forced`).
- `delay_ms`: added delay before sending.
- `next_hop`: the next hop port the loss and delay apply to

Only the A to B direction is affected. Leave `loss_rate` and `delay_ms` at 0 and `drop_id` at `null` for regular runs.

## Logging
Every host and router write to `log.txt` in the folder you run from. `log.txt` is always appended to and never overwritten, so it holds every run. Filter by `runId` to see one run. The fields are, in order
`device, event, src, dest, type, hopLimit, id, nextHop, reason, timestamp, runId`
- event: `send`, `receive`, `forward`, `delay`, `drop`, `timeout`, `route_update` (router recomputed its table in `dijkstra` mode), or `recovery` (sending host got its first echo after a link failure)
- hopLimit: for routers, this is the value after subtracting 1
- timestamp: `time.time()` in seconds
- runId: taken from the `RUN_ID` environment variable, `manual` if it isn't set

## Baseline experiment
2 delay settings (0 ms, 100 ms) and 2 loss settings (0%, 5%) on the A -> B link, 3 runs each with seeds 720, 721, and 722, 25 probes per run, upper path. The raw lines are in `log.txt` under run ids like `d0ms-l0pct-s720`.

## Extension experiment (Track A)
Static forwarding vs. Dijkstra under the same link failure. 3 runs each, upper path (`configUp`), 25 probes per run with a 0.5 s interval. The A-B link is cut partway through each run with `cp topologyFail.json topology.json`. We measure the probe success rate and the recovery time (time from the cut to the first echo over A -> C -> D).

To reproduce a Dijkstra run:
1. Start all 4 routers with `dijkstra` as the 3rd argument and the same `RUN_ID`
2. Start hostTwo listening, then hostOne sending with `0.5`
3. Partway through, run `cp topologyFail.json topology.json`
4. After the run, restore with `git checkout topology.json`

For a static run, do the same but leave out `dijkstra` (or use `static`).

To read the recovery time, the sending host prints it when the first echo comes back after the cut, and it also logs a `recovery` line for that run in `log.txt`.

## Wireshark evidence
- `evidence.pcapng`: capture on lo0 of the core network. Frame 1 is probe id 0 from hostOne (1111) to routerA (3333), and its JSON payload matches the log line. To show only our traffic, use the display filter
`udp.port in {1111, 2222, 3333, 4444, 5555, 6666}`
- `evidence_failure.pcapng`: capture on lo0 of a Dijkstra failure run, with the matching log in `log_wireshark_failure.txt` (run id `wireshark-dijkstra-fail`). To see routerA switching from routerB to routerC, use the display filter
`udp.srcport == 3333 && (udp.dstport == 4444 || udp.dstport == 5555)`

## Progress report
https://docs.google.com/document/d/1LUcgTT27H8fMWzxBuGkkyLF-lJxDqNsxl7OFqX1S9ac/edit?usp=sharing
