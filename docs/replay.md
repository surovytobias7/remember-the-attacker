# Replayer and bus

[`rta/replay.py`](../rta/replay.py) feeds a world's events to the detection pipeline in time
order. It is build sub-problem 4.

- **Order.** Events are delivered by timestamp, with ties broken by event id (the generator
  assigns ids in time order). Every delivery carries a sequence number. The order does not
  depend on the order of the input or on the replay speed.
- **Time.** The pipeline never reads the wall clock. A consumer's "now" is the `ts` of the
  delivery it is handling: a feature window ends there, and `seq` orders events within the
  same second. A run therefore gives the same result at full speed (evaluation) and slowed
  down (demo). `WorldClock` reports replay progress: the time of the latest event the replayer
  has started to publish. Consumers with queued deliveries are behind it, so it is for display
  and monitoring, not for features. It never moves backwards.
- **Bus.** `Bus` fans each delivery out to named subscribers. Each subscriber has its own
  bounded `Subscription` (`await get()`, or `async for`) and can be limited to some channels,
  for example the login agent to `login`. A full stream makes the replay wait, so a slow
  consumer slows the replay down instead of piling up memory. The end of a stream is a state,
  not a queued item: `get()` returns `END` once the stream has ended and keeps returning it.
  `close()` (after the last event) never waits: consumers first get what is already queued.
  If the replay fails or is cancelled, the bus is aborted: queued deliveries are dropped and a
  publisher still waiting for room is refused with `BusClosed`, so nothing can follow `END`.
- **Speed.** `speed` is in world seconds per real second; for example, 3600 replays one world
  hour per second. `None` replays as fast as the consumers allow. The replay keeps a position
  in world time that moves at `speed`, and an event is published when the position reaches it.
  A speed change keeps the position reached, `pause()` freezes it and `resume()` continues from
  it. A pause stops the next delivery from starting; a delivery whose fan-out has started
  completes, so every subscriber still sees the same sequence. Pacing uses a `Timer`
  (monotonic by default); the tests use a manual one to check every event's due time exactly.

```python
bus = Bus()
logins = bus.subscribe("login-agent", channels=["login"])
everything = bus.subscribe("case-manager")
replayer = Replayer(read_events(Path("out/seed-0/events.jsonl")), speed=None)
await asyncio.gather(replayer.run(bus), login_agent(logins), case_manager(everything))
```

## Gate

The gate: replay 2,000 events at full speed in under 2 s, in a deterministic order.
`tests/test_replay.py` replays 2,000 events, shuffled on input, with many sharing a second,
to one subscriber for all channels and one per channel. On the development machine (Windows)
this takes 7-9 ms with the default queue size and 20-27 ms with a queue of one. The other
tests check:

- the order, and that shuffled or reversed input gives the same sequence;
- that each channel subscriber gets the same relative order;
- that a lagging consumer computes the same features at full and paced speed;
- each event's due time, a speed change that keeps progress, a pause that freezes the
  position, and resume-then-pause, all with a manual timer instead of real time;
- that a pause lets a started fan-out finish and starts no other delivery;
- backpressure, abort on cancellation (also at the last event), a close that never waits, and
  that nothing follows `END`.
