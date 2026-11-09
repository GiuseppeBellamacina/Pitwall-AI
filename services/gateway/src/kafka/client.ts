import { Kafka, logLevel } from "kafkajs";
import { KAFKA_BROKER } from "../config";

export const kafka = new Kafka({ clientId: "gateway", brokers: [KAFKA_BROKER], logLevel: logLevel.WARN });
export const producer = kafka.producer();
