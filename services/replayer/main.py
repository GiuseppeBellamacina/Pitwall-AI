"""Replayer: downloads OpenF1 races, caches them and replays the playlist to Kafka in a loop.
Lifecycle on f1.session: session_start -> processor_ready (spark-stream) -> countdown -> race_start -> session_end.
"""

from replayer.conductor import Conductor
from replayer.config import RACES, SPEED
from replayer.race import Race


def main():
    races = [Race(s) for s in RACES]
    print("playlist: " + ", ".join(f"{r.session} {r.meta['circuit_short_name']}" for r in races) + f" | x{SPEED}", flush=True)
    conductor = Conductor()
    i = 0
    while True:
        conductor.run(races[i % len(races)], races[(i + 1) % len(races)])
        i += 1


if __name__ == "__main__":
    main()
