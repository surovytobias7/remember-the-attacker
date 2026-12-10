# Replayer and bus

[`rta/replay.py`](../rta/replay.py) feeds a world's events to the detection pipeline in time
order. It is build sub-problem 4.

- **Order.** Events are delivered by timestamp, with ties broken by event id (the generator
  assigns ids in time order). Every delivery carries a sequence number. The order does not
  depend on the order of the input or on the replay speed.
- **World clock.** `WorldClock` holds the world time of the last delivered event, and
  components ask it instead of the wall clock. A run therefore gives the same result at full
  speed (evaluation) and slowed down (demo). The clock never moves backwards.
- **Bus.** `Bus` fans each delivery out to named subscribers. Each subscriber has its own
  bounded `asyncio.Queue` and can be limited to some channels, for example the login agent
  to `login`. A full queue makes the replay wait, so a slow consumer slows the replay down
  instead of piling up memory. After the last event, every queue receives `END`. If the
  replay fails or is cancelled, the bus is aborted: queues still receive `END`, and a full
  queue drops its pending deliveries to make room.
- **Speed.** `speed` is in world seconds per real second; for example, 3600 replays one world
  hour per second. `None` replays as fast as the consumers allow. Speed can change while the
  replay runs, and the replay can pause and resume; the next event is then rescheduled from
  the current position.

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
this takes 6-13 ms with the default queue size and 30-38 ms with a queue of one. The test also
checks:

- the order, and that shuffled or reversed input gives the same sequence;
- that each channel subscriber gets the same relative order;
- speed spacing, a speed change and a pause;
- backpressure and abort on cancellation.
