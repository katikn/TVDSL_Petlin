"""Independent exhaustive check of the finite transition graph."""
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class State:
    phase: str
    pending: bool
    request_id: bool
    response_id: bool

    def __str__(self):
        return f"{self.phase}(p={int(self.pending)}, q={int(self.request_id)}, a={int(self.response_id)})"


INITIAL = State("idle", False, False, False)
MODES = {
    "fixed": (False, False, False),
    "stall": (True, False, False),
    "faulty": (False, True, True),
}
EXPECTED = {
    "fixed": (True, True, True, True, True),
    "stall": (True, True, True, False, False),
    "faulty": (False, False, False, False, False),
}


def valid_ack(s):
    return s.phase == "ack" and s.pending and s.request_id == s.response_id


def successors(s, stall, bad_reply, unsolicited):
    p, q, a = s.pending, s.request_id, s.response_id
    if s.phase == "idle":
        yield State("waiting", True, not q, a)
        if unsolicited:
            yield State("ack", p, q, q)
    elif s.phase == "waiting":
        yield State("ack", p, q, q)
        if stall:
            yield s
        if bad_reply:
            yield State("ack", p, q, not q)
    elif s.phase == "ack":
        if valid_ack(s):
            yield State("idle", False, q, a)
        else:
            yield State("error", p, q, a)
    elif s.phase == "error":
        yield s


def build_graph(flags):
    graph = {}
    parents = {INITIAL: None}
    queue = deque([INITIAL])
    while queue:
        s = queue.popleft()
        graph[s] = tuple(successors(s, *flags))
        assert graph[s], "Deadlock in the graph"
        for t in graph[s]:
            if t not in parents:
                parents[t] = s
                queue.append(t)
    return graph, parents


def fixed_point(graph, predicate, universal):
    # EF: exists a successor in the set. AF: all successors in the set.
    states = {s for s in graph if predicate(s)}
    sizes = [len(states)]
    test = all if universal else any
    while True:
        expanded = states | {
            s for s, edges in graph.items() if test(t in states for t in edges)
        }
        if expanded == states:
            return states, sizes
        states = expanded
        sizes.append(len(states))


def prefix(s, parents):
    path = []
    while s is not None:
        path.append(s)
        s = parents[s]
    return " -> ".join(str(t) for t in reversed(path))


def main():
    for mode, flags in MODES.items():
        graph, parents = build_graph(flags)
        af, af_sizes = fixed_point(graph, valid_ack, True)
        af_idle, idle_sizes = fixed_point(graph, lambda s: s.phase == "idle", True)
        violations = [
            [s for s in graph if s.phase == "error"],
            [s for s in graph if s.phase == "ack" and not s.pending],
            [s for s in graph if s.phase == "ack" and s.request_id != s.response_id],
            [s for s in graph if s.phase == "waiting" and s not in af],
            [s for s in graph if s not in af_idle],
        ]
        results = tuple(not v for v in violations)
        assert results == EXPECTED[mode], (mode, results)
        print(f"\n=== {mode} ===")
        print(f"Reachable states: {len(graph)}; edges: {sum(map(len, graph.values()))}")
        for s, edges in graph.items():
            print(f"  {s} -> {', '.join(map(str, edges))}")
        for name, result, bad in zip(("S1", "S2", "S3", "L1", "L2"), results, violations):
            print(f"{name}: {str(result).upper()}")
            if bad:
                print(f"  Shortest prefix to a violating state: {prefix(bad[0], parents)}")
        print(f"AF valid_ack iterations: {af_sizes}")
        print(f"AF idle iterations: {idle_sizes}")


if __name__ == "__main__":
    main()
