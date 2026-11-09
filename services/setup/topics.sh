# Topics are created explicitly: partitions and policies are part of the design
K="/opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --create --if-not-exists"
C="/opt/kafka/bin/kafka-configs.sh --bootstrap-server kafka:9092 --alter --entity-type topics"
for t in f1.location f1.telemetry f1.timing f1.race_control f1.weather f1.telemetry.agg \
         f1.insights f1.events f1.commentary f1.audio f1.questions f1.answers f1.dlq; do
  $K --topic $t --partitions 3 --replication-factor 1
done
# driver registry: compacted, keeps only the latest value per key
$K --topic f1.drivers --partitions 1 --replication-factor 1 --config cleanup.policy=compact
# race lifecycle (session_start, processor_ready, race_start, session_end): one partition = total order
$K --topic f1.session --partitions 1 --replication-factor 1
# UI requests to the replayer (replay speed): one partition, short retention
$K --topic f1.control --partitions 1 --replication-factor 1 --config retention.ms=3600000

# Races loop forever: bound the disk. High-frequency topics keep 1 h, the rest 1 day.
# segment.ms makes Kafka roll segments often enough for retention to actually delete them.
for t in f1.location f1.telemetry f1.telemetry.agg; do
  $C --entity-name $t --add-config retention.ms=3600000,segment.ms=600000
done
for t in f1.timing f1.race_control f1.weather f1.insights f1.events f1.commentary f1.audio f1.questions f1.answers f1.dlq f1.session; do
  $C --entity-name $t --add-config retention.ms=86400000,segment.ms=3600000
done
