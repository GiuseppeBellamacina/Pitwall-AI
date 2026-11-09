"""Kafka producer shared by the roles; every message carries the current session_key."""

import json

from confluent_kafka import Producer

from commentator.config import KAFKA
from commentator.session import SESSION

producer = Producer({"bootstrap.servers": KAFKA})


def send(topic, key, value):
    producer.produce(topic, key=key, value=json.dumps({"session_key": SESSION["current"], **value}))
    producer.poll(0)
