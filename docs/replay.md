# Replayer and bus

[`rta/replay.py`](../rta/replay.py) feeds a world's events to the detection pipeline in time
order. It is build sub-problem 4.

- **Order.** Events are delivered by timestamp, with ties broken by event id compared as text,
  the same order as the event store's `ORDER BY ts, event_id`. The generator must therefore
  assign zero-padded ids in time order (for example `ev-00001`, `ev-00002`, ...): unpadded,
  `e10` would come before `e2`. Every delivery carries a sequence number. The order does not depend
  on the order of the input or on the replay speed.
- **Time.** The pipeline never reads the wall clock. A consumer's "now" is the `ts` of the
  delivery it is handling: a feature window ends there, and `seq` orders events within the
  same second. A run therefore gives the same result at full speed (evaluation) and slowed
  down (demo). `WorldClock` reports replay progress: the time of the latest event the replayer
  has started to publish. Consumers with queued deliveries are behind it, so it is for display
  and monitoring, not for features. It never moves backwards. A delivery counts as started
  once its fan-out begins, so if someone else closes or aborts the bus while it waits for room,
  the clock (and the position at full speed) shows that delivery's time although nobody
  received it; `published` counts only deliveries handed to every interested subscriber.
- **Bus.** `Bus` fans each delivery out to named subscribers. Each subscriber has its own
  bounded `Subscription` (`await get()`, or `async for`) and can be limited to some channels,
  for example the login agent to `login`. A full stream makes the replay wait, so a slow
  consumer slows the replay down instead of piling up memory. The end of a stream is a state,
  not a queued item: `get()` returns `END` once the stream has ended and keeps returning it.
  `close()` (after the last event) never waits: consumers first get what is already queued.
  If the replay fails or is cancelled, the bus is aborted: queued deliveries are dropped and a
  publisher still waiting for room is refused with `BusClosed`, so nothing can follow `END`.
  Publishing is serialized, so even several publishing tasks give every subscriber one order.
  A delivery is handed to all interested subscribers at once, after every one of them has room:
  a publish cancelled or refused while waiting has given it to none, so all subscribers always
  hold the same prefix. If someone else closes or aborts the bus, a paused or waiting replay
  wakes and stops at once, without changing how the bus was ended (a close still delivers what
  is queued; cancelling the replay afterwards does not turn it into an abort), and `run()`
  returns the number published. `on_end()` listeners all run even if one raises; the first
  error is raised to whoever ended the bus. When the replay itself aborts the bus because it
  failed or was cancelled, a listener's error is dropped whatever its type (a cancellation
  too), so `run()` raises the original error or cancellation, the same exception object.
- **Speed.** `speed` is in world seconds per real second; for example, 3600 replays one world
  hour per second; it must be finite and positive. `None` replays as fast as the consumers
  allow. The replay keeps a position in world time that moves at `speed`, and an event is
  published when the position reaches it. A speed change keeps the position reached (also
  through full speed), `pause()` freezes it and `resume()` continues from
  it; the position never runs past the last event, so a very high speed cannot overflow. A
  pause stops the next delivery from starting, also one already waiting for another publisher
  (the replay checks its state again once the fan-out is free, and a switch from full speed to
  a finite speed in that moment also holds it back until it is due); a delivery whose fan-out has
  started completes, so every subscriber still sees the same sequence. Pacing uses a `Timer`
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
- backpressure (exactly two queued in a two-slot stream, the third publish waiting), abort on
  cancellation (also at the last event), a close that never waits, and that nothing follows
  `END`;
- a bus closed or aborted by someone else while the replay is paused, waiting or blocked;
- the position kept through full speed, one order for concurrent publishers, and invalid speeds;
- all-or-none fan-out when a waiting publish is cancelled or the bus closes, a pause while the
  replay waits for another publisher, a cancel after someone else's close, the controls at a
  speed of 10^12 under backpressure, and a failing `on_end` listener (also one that must not
  replace a cancellation, and a cancelling one that must not replace the replay's own failure);
- the clock after someone else ends the bus during a started fan-out, a switch from full speed
  to a finite speed while a delivery waits for another publisher, and ties broken by event id
  as text.
