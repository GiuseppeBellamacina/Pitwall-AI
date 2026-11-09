"""Query 2: per-driver strategy state (applyInPandasWithState) -> f1.insights, f1.events, f1.dlq."""

import json
from pathlib import Path

import pandas as pd
from pyspark.sql import functions as F
from pyspark.sql.streaming.state import GroupStateTimeout

from streaming.kafka_io import sink, source
from streaming.strategy import step


def update(key, pdfs, state):
    """Advance one driver's state (a JSON string); invalid rows go to the dead letter queue."""
    s = json.loads(state.get[0]) if state.exists else {}
    rows, bad = [], []
    for pdf in pdfs:
        for v in pdf["value"]:
            try:
                r = json.loads(v)
                if r["driver_number"] is None or not r["type"] or not r["date"]:
                    raise ValueError("missing required fields")
                rows.append(r)
            except Exception as e:
                bad.append(("f1.dlq", "", json.dumps({"source": "spark-stream", "error": repr(e), "value": v})))
    s, out = step(s, rows) if rows else (s, [])
    state.update((json.dumps(s),))
    yield pd.DataFrame(out + bad, columns=["topic", "key", "value"])


def strategy(spark, session: int, since_ms: int, ckpt: Path):
    t = source(spark, "f1.timing", session, since_ms).withColumn("driver_number", F.get_json_object("value", "$.driver_number"))
    out = t.groupBy("driver_number").applyInPandasWithState(
        update,
        outputStructType="topic string, key string, value string",
        stateStructType="state string",
        outputMode="update",
        timeoutConf=GroupStateTimeout.NoTimeout,
    )
    return sink(out, ckpt, "strategy", mode="update")
