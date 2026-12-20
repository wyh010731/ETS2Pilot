"""Associate GPS node order with directed map lanes; never use node chords as lanes."""

import json, math, heapq
from collections import deque
from ets2pilot.mapdata import database


def relevant_chain(plan, ego, display_full=False):
    """Nearest same-direction lane followed by unique routed successors only."""
    from ets2pilot.control.tracking import project

    candidates = []
    for identity, points in plan["geometry"].items():
        p = project(points, ego.x, ego.y, ego.z, ego.forward)
        if p and p[0] < 3:
            candidates.append((p[0] + (1 - p[7]) * 3, identity))
    candidates.sort()
    if display_full and plan.get("ranks"):
        first = min(plan["ranks"].values())
        starts = [lane for lane, rank in plan["ranks"].items() if rank == first]
        # Full-route display must not disappear when Ego is outside the route or
        # between lane candidates. This seed is for visualization, not control.
        start = min(
            starts,
            key=lambda lane: math.dist(
                plan["geometry"][lane][0], (ego.x, ego.y, ego.z)
            ),
        )
        candidates = [(0.0, plan.get("ego_start", start))]
    if not candidates:
        return (), "当前位置未匹配导航车道"
    if len(candidates) > 1 and candidates[1][0] - candidates[0][0] < 0.5:
        return (), "当前车道有歧义，未选择蓝色轨迹"
    identity = candidates[0][1]
    chain = []
    seen = set()
    gaps = 0
    while identity not in seen:
        seen.add(identity)
        chain.append(identity)
        nxt = plan["successors"].get(identity)
        if nxt is None:
            ranks = plan.get("ranks", {})
            past = [ranks[x] for x in chain if x in ranks]
            remaining = [
                (rank, lane)
                for lane, rank in ranks.items()
                if past and rank > max(past) and lane not in seen
            ]
            if not remaining:
                break
            rank = min(r for r, _ in remaining)
            end = plan["geometry"][identity][-1]
            choices = [lane for r, lane in remaining if r == rank]
            identity = min(
                choices, key=lambda lane: math.dist(end, plan["geometry"][lane][0])
            )
            gaps += 1
            continue
        a, b = plan["geometry"][identity], plan["geometry"][nxt]
        u = (a[-1][0] - a[-2][0], a[-1][2] - a[-2][2])
        v = (b[1][0] - b[0][0], b[1][2] - b[0][2])
        norm = math.hypot(*u) * math.hypot(*v)
        if (
            math.dist(a[-1], b[0]) > 1.5
            or not norm
            or (u[0] * v[0] + u[1] * v[1]) / norm < 0.8
        ):
            break
        identity = nxt
    complete = identity in plan.get("destination_lanes", ())
    return tuple(chain), (
        f"全程分段显示 · {gaps} 处拓扑断口（未连接控车）"
        if gaps
        else (
            "已连接至导航末端" if complete else "路线存在拓扑断口，当前显示可连接部分"
        )
    )


def connect_ego(filename, plan, ego):
    """Find a real directed connector from current lane, including prefab lanes."""
    from ets2pilot.control.tracking import project

    with database.connect(filename) as db:
        candidates = []
        cache = {}
        for row in database.spatial_rows(
            db, (ego.x - 15, ego.z - 15, ego.x + 15, ego.z + 15), limit=10000
        ):
            if row["kind"] not in database.NAVIGATION:
                continue
            pts = json.loads(row["geometry_json"])
            projection = project(pts, ego.x, ego.y, ego.z, ego.forward)
            if projection and projection[0] < 3:
                candidates.append((projection[0] + 3 * (1 - projection[7]), row["id"]))
                cache[row["id"]] = pts
        candidates.sort()
        if not candidates:
            plan["connector_message"] = "自车未匹配同向同高度地图轨迹"
            return plan
        if len(candidates) > 1 and candidates[1][0] - candidates[0][0] < 0.5:
            plan["connector_message"] = "自车车道匹配有歧义"
            return plan
        start = candidates[0][1]
        if start not in plan["destination_reachable"]:
            from ets2pilot.control.lane_change import connect_sibling

            source = db.execute(
                "SELECT source_uid FROM lanes WHERE id=?", (start,)
            ).fetchone()
            siblings = (
                [
                    r[0]
                    for r in db.execute(
                        "SELECT id FROM lanes WHERE source_uid=?", (source[0],)
                    )
                ]
                if source
                else []
            )
            if connect_sibling(filename, plan, start, cache[start], ego, siblings):
                return plan
        queue = [(0.0, start)]
        costs = {start: 0.0}
        parents = {}
        end = None
        while queue and len(costs) < 3000:
            cost, lane = heapq.heappop(queue)
            if cost != costs[lane] or cost > 1000:
                continue
            if lane in plan["destination_reachable"] or lane in plan.get("ranks", {}):
                end = lane
                break
            a = cache.get(lane) or plan["geometry"].get(lane)
            if not a:
                item = database.properties(db, lane)
                if not item:
                    continue
                a = item["points"]
                cache[lane] = a
            for (nxt,) in db.execute(
                "SELECT DISTINCT to_id FROM edges WHERE from_id=?", (lane,)
            ):
                item = database.properties(db, nxt)
                if not item or item["kind"] not in database.NAVIGATION:
                    continue
                b = item["points"]
                cache[nxt] = b
                if len(a) < 2 or len(b) < 2 or math.dist(a[-1], b[0]) > 1.5:
                    continue
                u = (a[-1][0] - a[-2][0], a[-1][2] - a[-2][2])
                v = (b[1][0] - b[0][0], b[1][2] - b[0][2])
                norm = math.hypot(*u) * math.hypot(*v)
                if not norm or sum(x * y for x, y in zip(u, v)) / norm < 0.8:
                    continue
                value = cost + max(0.01, sum(math.dist(p, q) for p, q in zip(b, b[1:])))
                if value < costs.get(nxt, float("inf")):
                    costs[nxt] = value
                    parents[nxt] = lane
                    heapq.heappush(queue, (value, nxt))
        if end is None:
            plan["connector_message"] = (
                "自车可定位，但1000m内未找到至导航的连续有向连接"
            )
            return plan
        path = [end]
        while path[-1] != start:
            path.append(parents[path[-1]])
        path.reverse()
        for lane in path:
            if lane in cache:
                plan["geometry"][lane] = tuple(tuple(p) for p in cache[lane])
        for a, b in zip(path, path[1:]):
            plan["successors"][a] = b
        plan["lanes"] = plan["lanes"] | frozenset(path)
        if end in plan["destination_reachable"]:
            plan["destination_reachable"] = plan["destination_reachable"] | frozenset(
                path
            )
        plan["ego_start"] = start
        plan["connector_message"] = f"自车接入成功：{len(path)}段（含道路/路口）"
        return plan


def build_plan(filename, uids, ego=None):
    order = {f"{uid:016x}": i for i, uid in reversed(list(enumerate(uids)))}
    with database.connect(filename) as db:
        nodes = {
            r[0]: (r[1], r[2], r[3])
            for r in db.execute("SELECT uid,x,y,z FROM source_nodes")
            if r[0] in order
        }
        roads = {}
        road_forward = {}
        prefabs = set()
        for uid, raw in db.execute("SELECT uid,properties_json FROM road_sources"):
            p = json.loads(raw)
            a, b = p.get("node0"), p.get("node1")
            if (
                a in order
                and b in order
                and abs(order[a] - order[b]) == 1
                and a in nodes
                and b in nodes
            ):
                roads[uid] = (a, b) if order[a] < order[b] else (b, a)
                road_forward[uid] = order[a] < order[b]
        for uid, raw in db.execute("SELECT uid,properties_json FROM prefab_instances"):
            if len(set(json.loads(raw).get("nodeUids", ())) & order.keys()) >= 1:
                prefabs.add(uid)
        lanes = {}
        ranks = {}
        geometry = {}
        memberships = {}
        for lane, road, raw in db.execute(
            "SELECT lane_id,road_uid,range_json FROM lane_road_sources"
        ):
            if road in roads:
                span = json.loads(raw) if raw else None
                if span is not None and span.get("forward") == road_forward[road]:
                    memberships.setdefault(lane, []).append(road)
        # Prefab navigation can span several linked prefab instances; those
        # intermediates need not contain a GPS control node themselves.
        identities = {
            r[0]: (r[1], r[2])
            for r in db.execute("SELECT id,kind,source_uid FROM lanes")
        }
        adjacency = {}
        for a, b in db.execute("SELECT DISTINCT from_id,to_id FROM edges"):
            adjacency.setdefault(a, []).append(b)
            adjacency.setdefault(b, []).append(a)
        pending = deque(
            lane
            for lane, (_, source) in identities.items()
            if source in roads or source in prefabs
        )
        visited = set(pending)
        while pending:
            for nxt in adjacency.get(pending.popleft(), ()):
                kind, source = identities.get(nxt, ("", ""))
                if kind == "prefab_navigation" and nxt not in visited:
                    visited.add(nxt)
                    prefabs.add(source)
                    pending.append(nxt)
        for identity, kind, source, raw in db.execute(
            "SELECT id,kind,source_uid,geometry_json FROM lanes"
        ):
            if (
                source not in roads
                and source not in prefabs
                and identity not in memberships
            ):
                continue
            pts = json.loads(raw)
            if len(pts) < 2:
                continue
            if identity in memberships:
                ranks[identity] = min(
                    order[roads[uid][0]] for uid in memberships[identity]
                )
            elif source in roads:
                a, b = roads[source]
                u, v = nodes[a], nodes[b]
                if (pts[-1][0] - pts[0][0]) * (v[0] - u[0]) + (
                    pts[-1][2] - pts[0][2]
                ) * (v[2] - u[2]) <= 0:
                    continue
                ranks[identity] = order[a]
            lanes[identity] = source
            geometry[identity] = tuple(tuple(p) for p in pts)
        edges = {}
        for a, b in db.execute("SELECT DISTINCT from_id,to_id FROM edges"):
            if a in lanes and b in lanes:
                edges.setdefault(a, []).append(b)
    selected = {}
    for start, options in edges.items():
        viable = []
        for option in options:
            queue = deque([(option, 0)])
            seen = {start}
            found = False
            while queue:
                lane, depth = queue.popleft()
                if lane in seen or depth > 60:
                    continue
                seen.add(lane)
                if lane in ranks and (
                    start not in ranks or ranks[lane] >= ranks[start]
                ):
                    found = True
                    break
                queue.extend((n, depth + 1) for n in edges.get(lane, ()))
            if found:
                viable.append(option)
        if len(viable) == 1:
            selected[start] = viable[0]
    # Solve toward the final routed road globally. A local fork can have several
    # viable options; distance-to-destination resolves it without drawing them all.
    reverse = {}
    valid_edges = {}
    lengths = {
        lane: sum(math.hypot(b[0] - a[0], b[2] - a[2]) for a, b in zip(pts, pts[1:]))
        for lane, pts in geometry.items()
    }
    for a, options in edges.items():
        for b in options:
            if a in ranks and b in ranks and ranks[b] < ranks[a]:
                continue
            pts, more = geometry[a], geometry[b]
            u = (pts[-1][0] - pts[-2][0], pts[-1][2] - pts[-2][2])
            v = (more[1][0] - more[0][0], more[1][2] - more[0][2])
            norm = math.hypot(*u) * math.hypot(*v)
            if (
                math.dist(pts[-1], more[0]) > 1.5
                or not norm
                or sum(x * y for x, y in zip(u, v)) / norm < 0.8
            ):
                continue
            cost = max(0.01, lengths[b]) + math.dist(pts[-1], more[0])
            reverse.setdefault(b, []).append((a, cost))
            valid_edges.setdefault(a, []).append((b, cost))
    last = max(ranks.values(), default=-1)
    targets = {lane for lane, rank in ranks.items() if rank == last}
    # Only bridge dead-end routed road lanes; no blanket nearest-endpoint edges.
    from ets2pilot.control.connector import (
        connect_endpoints,
        map_outlines,
        reconnect_with_runup,
    )

    generated = set()
    anchor_ranks = dict(ranks)
    for lane in tuple(geometry):
        if lane in ranks or valid_edges.get(lane):
            continue
        pending = deque([(lane, 0)])
        seen = set()
        found = []
        while pending:
            item, depth = pending.popleft()
            if item in seen or depth > 40:
                continue
            seen.add(item)
            if item in ranks:
                found.append(ranks[item])
                continue
            pending.extend(
                (previous, depth + 1) for previous, _ in reverse.get(item, ())
            )
        if found and len(set(found)) == 1:
            anchor_ranks[lane] = found[0]
    for start in tuple(anchor_ranks):
        if start in targets:
            continue
        following = [rank for rank in ranks.values() if rank > anchor_ranks[start]]
        if not following:
            continue
        next_rank = min(following)
        choices = []
        for end in ranks:
            if ranks[end] != next_rank:
                continue
            points = connect_endpoints(
                geometry[start],
                geometry[end],
                outlines=map_outlines(filename, geometry[start], geometry[end]),
            )
            if points:
                choices.append(
                    (
                        sum(math.dist(a, b) for a, b in zip(points, points[1:])),
                        end,
                        points,
                    )
                )
        choices.sort(key=lambda item: item[0])
        if not choices or (len(choices) > 1 and choices[1][0] - choices[0][0] < 1.0):
            continue
        length, end, points = choices[0]
        identity = "spline:" + start + ">" + end
        geometry[identity] = points
        generated.add(identity)
        valid_edges.setdefault(start, []).append((identity, length))
        valid_edges[identity] = [(end, max(0.01, lengths[end]))]
        reverse.setdefault(identity, []).append((start, length))
        reverse.setdefault(end, []).append((identity, max(0.01, lengths[end])))
        selected[start] = identity
        selected[identity] = end
    lanes.update({identity: "generated_connector" for identity in generated})
    distance = {lane: 0.0 for lane in targets}
    queue = [(0.0, lane) for lane in targets]
    heapq.heapify(queue)
    global_next = {}
    while queue:
        cost, lane = heapq.heappop(queue)
        if cost != distance[lane]:
            continue
        for previous, weight in reverse.get(lane, ()):
            candidate = cost + weight
            if candidate < distance.get(previous, float("inf")):
                distance[previous] = candidate
                global_next[previous] = lane
                heapq.heappush(queue, (candidate, previous))
    # Route endpoints may lie in disconnected map components. Solve each ordered
    # road-to-road section as well, so a distant gap does not truncate earlier forks.
    for start in sorted(ranks, key=lambda x: ranks[x], reverse=True):
        pending = [(0.0, start)]
        costs = {start: 0.0}
        parents = {}
        destinations = []
        while pending:
            cost, lane = heapq.heappop(pending)
            if cost != costs[lane]:
                continue
            if lane != start and lane in ranks:
                if ranks[lane] > ranks[start]:
                    destinations.append((ranks[lane], cost, lane))
                continue
            for nxt, weight in valid_edges.get(lane, ()):
                value = cost + weight
                if value < costs.get(nxt, float("inf")):
                    costs[nxt] = value
                    parents[nxt] = lane
                    heapq.heappush(pending, (value, nxt))
        if destinations:
            _, _, lane = min(destinations)
            while lane != start:
                previous = parents[lane]
                selected[previous] = lane
                lane = previous
    selected.update(global_next)
    for lane in targets:
        selected.pop(lane, None)
    plan = dict(
        nodes=nodes,
        lanes=frozenset(lanes),
        successors=selected,
        geometry=geometry,
        destination_lanes=frozenset(targets),
        destination_reachable=frozenset(distance),
        ranks=ranks,
        generated=frozenset(generated),
    )
    if ego is not None:
        chain, _ = relevant_chain(plan, ego, True)
        gaps = [
            (a, b) for a, b in zip(chain, chain[1:]) if plan["successors"].get(a) != b
        ]
        with database.connect(filename) as db:
            for start, end in gaps:
                pending = [(0.0, start)]
                costs = {start: 0.0}
                parents = {}
                cache = dict(plan["geometry"])
                while pending and len(costs) < 10000:
                    cost, lane = heapq.heappop(pending)
                    if cost != costs[lane] or cost > 5000:
                        continue
                    if lane == end:
                        break
                    a = cache[lane]
                    for (nxt,) in db.execute(
                        "SELECT DISTINCT to_id FROM edges WHERE from_id=?", (lane,)
                    ):
                        if nxt not in cache:
                            item = database.properties(db, nxt)
                            if not item or item["kind"] not in database.NAVIGATION:
                                continue
                            cache[nxt] = tuple(tuple(p) for p in item["points"])
                        b = cache[nxt]
                        if len(a) < 2 or len(b) < 2 or math.dist(a[-1], b[0]) > 1.5:
                            continue
                        u = (a[-1][0] - a[-2][0], a[-1][2] - a[-2][2])
                        v = (b[1][0] - b[0][0], b[1][2] - b[0][2])
                        norm = math.hypot(*u) * math.hypot(*v)
                        if not norm or sum(x * y for x, y in zip(u, v)) / norm < 0.8:
                            continue
                        value = cost + max(
                            0.01, sum(math.dist(p, q) for p, q in zip(b, b[1:]))
                        )
                        if value < costs.get(nxt, float("inf")):
                            costs[nxt] = value
                            parents[nxt] = lane
                            heapq.heappush(pending, (value, nxt))
                if end not in parents:
                    points = connect_endpoints(
                        plan["geometry"][start],
                        plan["geometry"][end],
                        multilane=True,
                        outlines=map_outlines(
                            filename, plan["geometry"][start], plan["geometry"][end]
                        ),
                    )
                    if points is None:
                        runup = reconnect_with_runup(
                            filename, plan["geometry"][start], plan["geometry"][end]
                        )
                        if runup:
                            plan["geometry"][start], points, plan["geometry"][end] = (
                                runup
                            )
                    if points:
                        identity = "spline:multilane:" + start + ">" + end
                        plan["geometry"][identity] = points
                        plan["generated"] = plan["generated"] | {identity}
                        plan["lanes"] = plan["lanes"] | {identity}
                        plan["successors"][start] = identity
                        plan["successors"][identity] = end
                    continue
                path = [end]
                while path[-1] != start:
                    path.append(parents[path[-1]])
                path.reverse()
                for a, b in zip(path, path[1:]):
                    plan["successors"][a] = b
                for lane in path:
                    plan["geometry"][lane] = cache[lane]
                plan["lanes"] = plan["lanes"] | frozenset(path)
        reached = set(plan["destination_lanes"])
        changed = True
        while changed:
            more = {a for a, b in plan["successors"].items() if b in reached}
            changed = bool(more - reached)
            reached.update(more)
        plan["destination_reachable"] = frozenset(reached)
        return connect_ego(filename, plan, ego)
    return plan
