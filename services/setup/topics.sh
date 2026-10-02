# Topics are created explicitly: partitions and policies are part of the design
K="/opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --create --if-not-exists"
for t in f1.location f1.telemetry f1.timing f1.race_control f1.weather f1.telemetry.agg \
         f1.insights f1.events f1.commentary f1.audio f1.questions f1.answers f1.dlq; do
  $K --topic $t --partitions 3 --replication-factor 1
done
# driver registry: compacted, keeps only the latest value per key
$K --topic f1.drivers --partitions 1 --replication-factor 1 --config cleanup.policy=compact
