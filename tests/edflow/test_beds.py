import simpy

from edflow.sim.beds import BedPool


def test_waiting_served_by_priority_at_release_time():
    env = simpy.Environment()
    pool = BedPool(env, "BOX", 1)
    prio = {1: 0.0, 2: 5.0, 3: 1.0}
    granted = []
    for pid in (0, 1, 2, 3):
        prio.setdefault(pid, 0.0)
        pool.request(pid, prio.__getitem__).callbacks.append(lambda e, pid=pid: granted.append(pid))
    env.run()
    assert granted == [0]
    assert pool.waiting == [1, 2, 3]
    prio[1] = 10.0  # priority changes while waiting
    pool.release(0)
    env.run()
    assert granted == [0, 1]
    pool.release(1)
    env.run()
    assert granted == [0, 1, 2]


def test_ties_are_fifo():
    env = simpy.Environment()
    pool = BedPool(env, "BOX", 0)
    for pid in (5, 3, 4):
        pool.request(pid, lambda _pid: 0.0)
    pool.capacity = 1
    assert pool.used == 1 and pool.waiting == [3, 4]


def test_capacity_increase_serves_waiting_and_zero_capacity_queues():
    env = simpy.Environment()
    pool = BedPool(env, "TRIAGE", 0)
    events = [pool.request(pid, lambda _pid: 0.0) for pid in range(3)]
    assert pool.used == 0 and pool.waiting == [0, 1, 2]
    pool.capacity = 2
    assert pool.used == 2 and pool.waiting == [2]
    assert events[0].triggered and events[1].triggered and not events[2].triggered


def test_cancel_removes_waiting_request():
    env = simpy.Environment()
    pool = BedPool(env, "BOX", 0)
    pool.request(1, lambda _pid: 0.0)
    pool.request(2, lambda _pid: 0.0)
    pool.cancel(1)
    assert pool.waiting == [2]
