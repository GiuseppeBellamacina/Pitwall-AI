# I servizi di PitWall AI: cosa fanno e perché

PitWall è composto da **14 servizi** e **4 job di inizializzazione**, tutti in Docker. I servizi comunicano quasi esclusivamente attraverso Kafka: nessuno chiama direttamente un altro, tranne il gateway, che fa da proxy verso `geo`, `tts` ed Elasticsearch.

```text
OpenF1 ─► replayer ─► Kafka ─► spark-stream ─► Kafka ─► commentator / engineer ◄─► ollama
                        │                         │            │
                        │                         │            └─► f1.commentary ─► tts
                        ▼                         ▼
                    logstash ─► elasticsearch ─► kibana
MultiViewer + OSM + Esri ─► geo ──┐
                                  ▼
                 gateway (Bun) ◄── Kafka, ES, geo, tts ──► browser (React + three.js)
```

## Indice

| Servizio | Ruolo in una riga |
|---|---|
| [kafka](#kafka) | Spina dorsale degli eventi |
| [kafka-init](#kafka-init) | Crea i topic in modo esplicito |
| [kafka-ui](#kafka-ui) | Finestra su topic, messaggi e consumer lag |
| [replayer](#replayer) | Porta la gara (dati OpenF1) dentro Kafka in tempo reale |
| [geo](#geo) | Ricostruisce il mondo reale attorno al circuito |
| [spark-stream](#spark-stream) | Calcola la strategia in streaming |
| [ollama](#ollama--ollama-pull) | LLM locale su GPU |
| [commentator](#commentator) | Telecronaca |
| [engineer](#engineer) | Race engineer con cui parlare |
| [tts](#tts) | Voce della telecronaca |
| [logstash](#logstash) | Copia gli eventi da Kafka a Elasticsearch |
| [elasticsearch](#elasticsearch--es-setup) | Archivio storico interrogabile |
| [kibana](#kibana--kibana-setup) | Dashboard di analisi |
| [gateway](#gateway--ui) | Unico ingresso del browser, che serve anche la UI |

---

## kafka
**Cosa fa.** Broker Apache Kafka 3.9 in modalità KRaft, quindi senza ZooKeeper. Tutti gli eventi della gara passano di qui, in topic `f1.*` da 3 partizioni.

**Perché.**
- Disaccoppia chi produce i dati da chi li usa: il replayer non sa che esistono Spark, la telecronaca o la UI. Si può aggiungere un consumer (per esempio `tts`) senza toccare nient'altro.
- Il log è persistente e rileggibile: i servizi ricostruiscono il proprio stato rileggendolo dall'inizio (event sourcing).
- Ho scelto la 3.9 e non la 4.x perché Kafka 4 ha eliminato vecchie versioni del protocollo, e il client JavaScript del gateway (kafkajs) rischia di non funzionare.

**Pattern:** Event-Driven, Publish/Subscribe, Event Sourcing.

## kafka-init
**Cosa fa.** Job una tantum che crea tutti i topic con partizioni e policy esplicite. `f1.drivers` è *compacted*: tiene solo l'ultimo valore per pilota.

**Perché.** La topologia dei topic è parte del design e va dichiarata, non lasciata alla creazione automatica.

## kafka-ui
**Cosa fa.** Interfaccia web (porta 8080) per vedere topic, messaggi e lag dei consumer group.

**Perché.** All'esame fa vedere concretamente che i dati scorrono e che i consumer stanno al passo.

## replayer
**Cosa fa.**
1. Scarica una sessione storica da OpenF1: posizioni e telemetria a 3,7 Hz, giri, distacchi, gomme, soste, direzione gara, meteo.
2. La mette in cache in `./data`.
3. La ripubblica su Kafka alla velocità `SPEED`, rispettando i tempi reali tra un evento e l'altro.
4. Fonde tutte le sorgenti con un merge k-way (`heapq.merge`), quindi a memoria costante anche con oltre 700 mila righe.

**Perché.**
- **Il live di OpenF1 è a pagamento, lo storico è gratuito**: il replay permette una demo sempre disponibile.
- La cache serve anche perché **durante una sessione F1 live OpenF1 blocca tutte le richieste non autenticate, comprese quelle allo storico**.
- Normalizza i dati in uno schema interno:
  - un giro diventa noto *a fine giro*, non quando inizia;
  - `"+1 LAP"` diventa `null`.
  
  In questo modo il resto del sistema non dipende dai capricci della sorgente.

**Pattern:** Adapter / Anti-Corruption Layer, Producer.

## geo
**Cosa fa.** Costruisce la scena 3D georeferenziata del circuito e la serve via HTTP.
1. Da **MultiViewer** prende il tracciato pulito, le curve numerate e il **tempo perso in pit lane reale** (Monza: 25,4 s; 16,1 s con safety car; 18,4 s con virtual safety car). È nello stesso sistema di coordinate della telemetria F1.
2. **Georeferenzia** il tracciato sulla mappa reale di OpenStreetMap:
   - una correlazione FFT trova rotazione e traslazione globali;
   - poi l'ICP con Umeyama rifinisce scala, rotazione e traslazione.
   
   Su Monza l'errore mediano è di 2,1 m.
3. Scarica da OSM edifici con altezza, boschi e acqua, e i nomi reali delle curve ("Variante del Rettifilo", "Lesmo 1", "Curva Alboreto"…).
4. Scarica il rilievo dalle tile Terrarium e la foto satellitare dalle tile Esri.
5. Converte tutto nel sistema di coordinate F1 e calcola le direzioni nord/est, che servono per il sole.

**Perché.** È ciò che rende la vista 3D diversa dalle solite mappe: la gara corre nel luogo vero. Viene costruita una volta sola e poi letta dalla cache (Cache-Aside); i server Overpass, spesso sovraccarichi, vengono gestiti con mirror multipli e retry.

**Pattern:** Cache-Aside, Retry con backoff, servizio di arricchimento dati.

## spark-stream
**Cosa fa.** Un job Spark Structured Streaming con due query:
1. **Finestre di 10 s sulla telemetria** di ogni pilota, in event time con watermark: velocità media e massima, acceleratore, freno, DRS. Escono su `f1.telemetry.agg`.
2. **Stato per pilota** con `applyInPandasWithState`:
   - passo sugli ultimi 5 giri;
   - degrado gomme (regressione lineare tra tempo sul giro ed età della gomma);
   - probabilità di sosta;
   - finestra di undercut.
   
   Emette anche gli eventi: sorpasso, sosta, gomme nuove, duello in zona DRS, gomme in calo. Escono su `f1.insights` e `f1.events`; i messaggi malformati finiscono su `f1.dlq`.

**Perché.** È il cuore analitico ed è la tecnologia centrale del corso. La logica sta in una funzione Python pura (`strategy.py`), testabile senza Spark; Spark porta stato distribuito, checkpoint e tolleranza ai guasti. Il checkpoint è legato alla sessione: un replay nuovo richiede un checkpoint nuovo.

**Pattern:** Stream Processing, Stateful Processing, Dead Letter Queue, Pipes & Filters.

## ollama / ollama-pull
**Cosa fanno.** Ollama esegue l'LLM sulla GPU (default `qwen3:4b-instruct`); `ollama-pull` scarica il modello al primo avvio.

**Perché.** Il requisito era un'AI completamente locale. Stanno nel profilo compose `ai`, perché su una GPU da 4 GB l'LLM è al limite: senza profilo il sistema funziona comunque, in modalità template.

## commentator
**Cosa fa.**
1. Ascolta eventi e insights e mantiene una vista materializzata della gara.
2. Ogni pochi secondi sceglie gli eventi più importanti (direzione gara > sorpasso > duello > sosta…).
3. Compone la telecronaca in italiano e la pubblica su `f1.commentary`. Di default usa frasi a template, traducendo anche i messaggi più comuni della direzione gara (penalità, track limits, safety car…). Con `COMMENTARY_LLM=true` la riformula l'LLM.

**Perché.**
- **Throttling:** a 5x arrivano più eventi di quanti l'LLM riesca a raccontare.
- **Circuit breaker:** se Ollama non risponde, passa a frasi a template e riprova dopo 30 s.
- Ricostruisce lo stato rileggendo Kafka dall'inizio, ma racconta solo gli eventi nuovi.

**Pattern:** Circuit Breaker + Fallback, Throttling, Materialized View, Event Sourcing.

## engineer
**Cosa fa.** Stessa immagine del commentator, con `ROLE=engineer`. Risponde alle domande che arrivano su `f1.questions` con un **agent a tool-calling**: l'LLM chiama funzioni come `get_driver`, `compare_drivers` e `strategy_alerts`, che leggono lo stato live. La risposta va su `f1.answers` con lo stesso `correlation_id`. Senza LLM risponde comunque, riconoscendo nella domanda i piloti e parole chiave come "undercut" o "gomme".

**Perché.**
- Le risposte si basano su dati veri, non su allucinazioni.
- Il consumer group condiviso permette di scalarlo (`--scale engineer=2`).

**Pattern:** Request-Reply su messaging, Competing Consumers, Agent con tool.

## tts
**Cosa fa.** Ascolta `f1.commentary`, sintetizza la frase in un wav, lo serve via HTTP e pubblica l'URL su `f1.audio`. La UI lo riproduce se l'utente attiva la voce, mostrando in sovrimpressione proprio il testo in onda. Ha due motori intercambiabili:
- **Piper** (CPU, default): voce italiana più una voce inglese;
- **Chatterbox Multilingual** (GPU, con `-GPU`): voce naturale, tono da telecronaca regolabile, imitazione facoltativa di una voce di riferimento.

Il testo viene diviso in segmenti italiano/inglese: i messaggi della direzione gara rimasti in inglese vengono letti con pronuncia inglese.

**Perché.**
- Dà la voce alla telecronaca anche senza GPU e senza LLM.
- **Latest-wins:** se mentre sintetizza arrivano più frasi, legge solo la più recente, quindi la voce non resta mai indietro rispetto alla gara.
- È un consumer aggiunto senza modificare nessun altro servizio: la prova concreta del disaccoppiamento di Kafka.

**Pattern:** Strategy (motore TTS), Consumer indipendente, Latest-wins (load shedding), Dead Letter Queue.

## logstash
**Cosa fa.** Pipeline dichiarativa che copia i topic Kafka in indici Elasticsearch omonimi (`f1.timing` → `f1-timing`) e usa come timestamp l'ora dell'evento.

**Perché.** È lo strumento di ingestion del corso. Spostare dati da un sistema all'altro è configurazione, non codice applicativo.

## elasticsearch / es-setup
**Cosa fa.** Elasticsearch è l'archivio storico interrogabile. `es-setup` crea un index template che mappa tutti i numeri come `double`, così un primo valore intero non tronca i decimali successivi.

**Perché.** È il lato lettura del CQRS per lo storico: per esempio il grafico dei tempi sul giro del pilota selezionato. Kafka resta il lato scrittura.

**Pattern:** CQRS (read model).

## kibana / kibana-setup
**Cosa fa.** Kibana (porta 5601) per esplorare i dati; `kibana-setup` crea i data view `f1-*`.

**Perché.** Permette analisi ad hoc (stint, telemetria aggregata, penalità) senza scrivere codice.

## gateway + UI
**Cosa fa.** Un server **Bun**:
- consuma Kafka e tiene una vista in memoria, che invia come snapshot a ogni nuovo browser;
- trasmette gli aggiornamenti via WebSocket. Per posizioni, telemetria e ghost invia solo l'ultimo valore per pilota, ogni 200 ms (conflation);
- calcola **ghost lap e delta live** (`ghost.ts`);
- espone `/api/ask` (request-reply su Kafka), `/api/history` (Elasticsearch), `/api/scene` (verso `geo`) e `/api/audio` (verso `tts`);
- serve la UI React compilata.

La UI (React + three.js) offre:
- la classifica stile lavagna dei box, con la vista "arrivo previsto";
- la mappa 3D georeferenziata o 2D;
- una regia camera automatica (inseguimento, onboard, bordo pista, elicottero, carrellata);
- l'HUD onboard, il ghost del giro migliore, le linee dei duelli e il simulatore "Box ora?";
- la posizione reale del sole, la pioggia, la telecronaca in sovrimpressione con voce e la chat con il box.

**Perché.**
- Il browser ha un solo interlocutore e non vede mai Kafka né i servizi interni.
- La conflation evita di inondare il browser con circa 370 messaggi al secondo.

**Pattern:** API Gateway / Backend-for-Frontend, Materialized View, Conflation.

---

## Cosa rende PitWall diverso dagli altri progetti F1

- **La gara corre nel posto vero:** satellite, rilievo, edifici e boschi reali, allineati alla telemetria con errore di pochi metri, e curve con il loro nome.
- **Regia TV automatica** con stacchi tra inseguimento, onboard, telecamere a bordo pista ed elicottero.
- **"Box ora?"**: dove rientreresti fermandoti adesso, con il tempo perso in pit lane reale del circuito e i valori diversi in regime di safety car.
- **Ghost del giro migliore e delta live** calcolati in streaming.
- **Sole astronomico reale** per il luogo e l'ora della gara.
- **Telecronaca e race engineer in italiano** con AI locale, una voce e un fallback che funziona anche senza GPU.
