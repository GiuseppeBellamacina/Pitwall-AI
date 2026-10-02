# PitWall AI

Un **race engineer di Formula 1 con AI**, in tempo reale e interamente in locale.
Rigioca un Gran Premio vero (dati OpenF1) dentro una pipeline a microservizi su Docker:
- la gara scorre **nel luogo vero**, ricostruito in 3D da satellite, rilievo ed edifici reali, con una regia camera in stile TV;
- Spark calcola la strategia: distacchi, degrado gomme, undercut, probabilità di sosta, duelli in zona DRS;
- un LLM locale (Ollama) **commenta la gara in italiano**, anche con la voce, e **risponde alle domande** usando tool che leggono i dati live.

Cosa fa ogni servizio e perché: **[SERVIZI.md](SERVIZI.md)**.

Progetto per *Technologies for Advanced Programming* (UNICT, DMI).

## Architettura

```text
              ┌──────────── OpenF1 (storico 2023+, gratis) ────────────┐
              ▼                                                        │
         [replayer] ── adapter: normalizza + rigioca a velocità SPEED ─┘
              │
              ▼
   ┌─────────────────────── Kafka (KRaft) ───────────────────────┐
   │ f1.location  f1.telemetry  f1.timing  f1.race_control  ...  │
   └──┬───────────────┬──────────────────┬───────────────┬───────┘
      │               ▼                  │               │
      │        [spark-stream]            │               │
      │   • finestre 10s telemetria      │               │
      │   • stato per pilota (gomme,     │               │
      │     degrado, undercut, pit %)    │               │
      │        │ f1.insights f1.events   │               │
      │        ▼                         ▼               ▼
      │   [commentator] ◄──► [ollama]  [logstash] ──► [elasticsearch] ──► [kibana]
      │   [engineer]    ◄──►  (GPU)                          ▲
      │        │ f1.commentary / f1.answers                  │ /api/history
      ▼        ▼                                             │
   [gateway Bun] ── WebSocket + REST ──► [UI React + three.js] ─┘
        ▲      ▲
      [geo]  [tts] ◄── f1.commentary
   (OSM, satellite,   (voce Piper)
    rilievo, curve)
```

| Servizio | Tecnologia | Cosa fa |
|---|---|---|
| `replayer` | Python + uv | Scarica la sessione da OpenF1 e la tiene in cache su `./data`. Fa un merge k-way (`heapq.merge`) di tutte le sorgenti e le ripubblica su Kafka a velocità `SPEED`. |
| `kafka` + `kafka-init` | Apache Kafka 3.9 (KRaft) | Backbone degli eventi. I topic sono creati in modo esplicito; `f1.drivers` è *compacted*. |
| `kafka-ui` | kafbat | Permette di vedere topic, messaggi e consumer lag. |
| `geo` | Python + uv, numpy, Pillow | Allinea il tracciato F1 alla mappa reale (FFT + ICP/Umeyama, ~2 m di errore). Costruisce la scena con satellite Esri, rilievo Terrarium, edifici e boschi OSM e i nomi delle curve. |
| `spark-stream` | PySpark 4 Structured Streaming | Windowing in event time con watermark, più `applyInPandasWithState` per pilota. Emette eventi, tra cui i duelli in zona DRS. |
| `ollama` + `ollama-pull` | Ollama, `qwen3:4b-instruct` | LLM locale sulla GPU NVIDIA. |
| `commentator` | Python + uv | Telecronaca: eventi → throttle e priorità → LLM → `f1.commentary`. |
| `engineer` | Python + uv (stessa immagine, `ROLE=engineer`) | Agent con tool-calling: risponde alle domande su `f1.questions`. |
| `tts` | Python + uv, Piper (CPU) | Voce italiana della telecronaca: `f1.commentary` → wav → `f1.audio`. |
| `logstash` | Logstash 8 | Sink dichiarativo da Kafka a ES, con un indice per topic. |
| `elasticsearch` + `kibana` | 8.17 | Storico e dashboard. I data view sono creati da `kibana-setup`. |
| `gateway` | Bun + kafkajs | BFF: snapshot e stream via WebSocket, ghost lap e delta, proxy verso `geo` e `tts`, `/api/ask`, `/api/history`. Serve la UI. |
| UI | React + three.js (build con Bun) | Vedi la tabella "Funzioni" più sotto. |

## Funzioni

| Funzione | Dove |
|---|---|
| Mondo 3D reale (satellite, rilievo, edifici, boschi, curve con nome) più tribune, box, gantry e cordoli generati | `geo`, `web/src/scene3d.ts` |
| Regia camera automatica: inseguimento, onboard, bordo pista, elicottero, carrellata | `web/src/Track3D.tsx` |
| Click su un pilota (in classifica o sull'auto in 3D) per seguirlo; di nuovo click o `Esc` per tornare alla camera libera | `web/src/App.tsx` |
| HUD onboard: velocità, marcia, pedali, DRS, delta sul giro migliore | `web/src/Hud.tsx`, `gateway/ghost.ts` |
| Ghost car del giro migliore | `gateway/ghost.ts` |
| Battle radar: duelli entro 1 s evidenziati in classifica e in 3D, e raccontati in telecronaca | `web/src/strategy.ts`, `spark-stream/strategy.py` |
| "Box ora?": dove rientra il pilota se si ferma adesso (pit loss reale, con valori per safety car e virtual safety car) | `web/src/PitSim.tsx` |
| Arrivo previsto (proiezione da passo, degrado e soste mancanti) | `web/src/strategy.ts` |
| Sole astronomico reale per luogo e ora della gara, pioggia dai dati meteo | `web/src/sun.ts` |
| Telecronaca in sovrimpressione e voce italiana | `tts`, `web/src/App.tsx` |

## Design pattern (dove trovarli nel codice)

| Pattern | Dove |
|---|---|
| **Event-driven / Pub-Sub** | Nessun servizio chiama un altro direttamente: tutto passa da Kafka. |
| **Event Sourcing / Replay** | La gara è un log. `commentator`, `engineer` e `gateway` ricostruiscono lo stato rileggendo i topic dall'inizio. |
| **Adapter / Anti-Corruption Layer** | `replayer/main.py` → `timing_events()`:<br>• `date` diventa l'istante in cui il dato è noto (un giro, a fine giro);<br>• `"+1 LAP"` diventa `null`. |
| **CQRS + Materialized View** | Scrittura su Kafka. Lettura live dalle viste in memoria (`tools.STATE`, `view` nel gateway) e storica da ES. |
| **Pipes & Filters** | replayer → spark → commentator → gateway: ogni stadio fa una cosa sola. |
| **Request-Reply su messaging** | `/api/ask` → `f1.questions` → `f1.answers`, con correlation id (`gateway/index.ts`). |
| **Competing Consumers** | `engineer` usa un consumer group condiviso: `docker compose up -d --scale engineer=2`. |
| **Circuit Breaker + Fallback** | `commentator/main.py` → `Breaker`: dopo 3 errori passa a una telecronaca a template e riprova dopo 30 s. |
| **Throttling / Conflation** | La telecronaca esce al massimo ogni `COMMENTARY_EVERY` secondi, raccontando solo i 3 eventi più importanti. Il gateway invia solo l'ultima posizione per pilota, ogni 200 ms. |
| **Dead Letter Queue** | Spark e il commentator mandano i messaggi non validi su `f1.dlq`, che è indicizzato anche in ES. |
| **API Gateway / BFF** | `gateway` è l'unico ingresso del browser, anche verso `geo` e `tts` (proxy). |
| **Cache-Aside** | `geo` costruisce la scena una volta e la serve dalla cache in `data/<sessione>/`; anche il replayer lavora dalla cache. |
| **Health check** | `healthcheck` più `depends_on: condition: service_healthy / completed_successfully`. |

## Avvio

Requisiti:
- Docker Desktop con supporto GPU NVIDIA (WSL2);
- ~8 GB di RAM assegnati a Docker;
- `uv` e `bun` solo per lo sviluppo locale.

Su Windows ci sono tre script PowerShell nella cartella del progetto:

```powershell
.\start.ps1                  # avvia tutto (senza LLM); -Lite = solo i servizi della UI
.\start.ps1 -GPU             # PC con GPU NVIDIA: Ollama (LLM per il race engineer) + voce Chatterbox su GPU
.\replay.ps1                 # rigioca la gara da capo; opzioni: -Speed 2, -StartAt 20, -Session 9515, -GPU, -Lite
.\replay.ps1 -List           # elenca le gare disponibili (-Year 2023) e quali sono già in cache
.\stop.ps1                   # ferma tutto e azzera lo stato della gara (cache e modello restano)
```

**Cambio pista.** `.\replay.ps1 -Session <chiave>` basta: il replayer scarica la gara e `geo` costruisce in automatico la scena 3D del nuovo circuito (la prima volta circa 6 minuti; nel frattempo la UI usa la mappa semplificata). Provato su Monza (errore 2,1 m) e Imola (1,9 m, 63 giri, curve Tamburello, Villeneuve, Tosa, Piratella, Acque Minerali, Rivazza).

**Voce.** Sul portatile la voce è Piper (CPU), con una voce inglese per i messaggi della direzione gara rimasti in inglese. Con `-GPU` si usa Chatterbox Multilingual: voce più naturale, con tono regolabile (`TTS_EXAGGERATION`). Mettendo `voices/telecronista.wav` (10 secondi di parlato) il telecronista imita quella voce. La telecronaca resta a template (`COMMENTARY_LLM=false`): l'LLM serve al race engineer.

### Backend sul PC di casa, UI dal portatile

Il browser parla solo col gateway, quindi basta raggiungere **una porta, la 3000**.
- **[Tailscale](https://tailscale.com)** (consigliato, gratuito per uso personale): installalo sul PC di casa e sul portatile con lo stesso account, poi apri `http://<nome-pc-casa>:3000`. È una VPN privata, non espone nulla su internet e funziona da qualunque rete.
- **Cloudflare quick tunnel**, per mostrare la demo a qualcuno: sul PC di casa `cloudflared tunnel --url http://localhost:3000` dà un URL `https://….trycloudflare.com` pubblico e temporaneo, senza account.
- I port forwarding di VS Code funzionano, ma sono legati alla sessione dell'editor.

Oppure a mano:

```bash
cp .env.example .env
docker compose --profile ai up -d --build   # con LLM (serve GPU NVIDIA)
docker compose up -d --build                # senza LLM: telecronaca e race engineer in modalità template
```

Ollama e il download del modello stanno nel profilo compose `ai`. Senza quel profilo il circuit breaker resta aperto:
- la telecronaca viene generata da template;
- il race engineer risponde comunque coi dati, riconoscendo i piloti nominati e parole come "undercut", "gomme", "pit".

Il primo avvio è lento per questi motivi:
- `ollama-pull` scarica il modello (~2,5 GB);
- il replayer scarica la gara (~2 minuti, rispettando il rate limit di OpenF1), poi la tiene in cache in `./data`;
- `geo` costruisce la scena: circa 6 minuti la prima volta (tile satellitari e Overpass), poi istantaneo dalla cache;
- le immagini Spark e `tts` scaricano connettore Kafka e voce Piper durante la build.

> ⚠️ Durante una sessione F1 live, OpenF1 blocca **tutte** le richieste non autenticate, anche quelle allo storico. Le gare già in `./data` funzionano sempre.

| URL | Cosa |
|---|---|
| <http://localhost:3000> | UI PitWall |
| <http://localhost:8080> | Kafka UI (topic, messaggi, lag) |
| <http://localhost:5601> | Kibana (data view `f1-*` già creati) |
| <http://localhost:9200> | Elasticsearch |

### Configurazione (`.env`)

| Variabile | Default | Note |
|---|---|---|
| `SESSION_KEY` | `9590` | Monza 2024. Imola 2024 è `9515`; altre sessioni si trovano su `https://api.openf1.org/v1/sessions?year=2024&session_name=Race`. |
| `SPEED` | `5` | Velocità del replay (1 = tempo reale). |
| `START_AT_MIN` | `0` | Minuti di gara da saltare: lo stato si costruisce comunque in fast-forward. |
| `MODEL` | `qwen3:4b-instruct` | Con 4 GB di VRAM. Con più VRAM conviene `qwen3:8b`. Evita i modelli "thinking". |
| `COMMENTARY_EVERY` | `8` | Secondi minimi tra due telecronache. |

### Ripartire da zero / cambiare gara

Spark salva i checkpoint in `/checkpoints/<SESSION_KEY>`. Se il replay riparte, il tempo degli eventi torna indietro e watermark e stato si corrompono, quindi bisogna azzerare lo stato:

```bash
docker compose down
docker volume rm pitwall_kafka pitwall_spark-checkpoints pitwall_es   # il volume ollama (modello) resta
docker compose up -d
```

## Demo all'esame (scaletta)

1. **Dati che scorrono.** Kafka UI mostra i topic `f1.*` e il lag dei consumer group.
2. **UI live.** Le auto si muovono sulla mappa, la timing tower si aggiorna (gomme, distacchi, pit %) e la telecronaca AI scorre.
3. **Domanda al box.** "Chi rischia l'undercut?". Nei log di `engineer` si vedono i tool chiamati dall'agent.
4. **Kibana.** Gli indici `f1-*` crescono in tempo reale: lap time, stint, telemetria aggregata.
5. **Resilienza.** Con `docker compose stop ollama` la telecronaca passa a `template` e la pipeline non si ferma. Con `docker compose start ollama` l'LLM torna in funzione.
6. **Scalabilità.** `docker compose up -d --scale engineer=2` aggiunge un consumer al gruppo, che si ribilancia (competing consumers).
7. **DLQ.** Un messaggio corrotto in `f1.timing` finisce in `f1.dlq` invece di bloccare Spark:
   ```bash
   echo '{"session_key":9590,"type":"lap"}' | docker compose exec -T kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic f1.timing
   ```

## Sviluppo

```bash
# self-check della logica (senza Docker)
cd services/replayer    && uv run python main.py --selftest
cd services/commentator && uv run python main.py --selftest
cd services/spark-stream && uv run python strategy.py
cd services/geo         && uv run python main.py --selftest   # ICP su una pista sintetica
cd services/tts         && uv run python main.py --selftest
cd services/web         && bun test                           # strategia, sole
cd services/gateway     && bun test                           # ghost lap

# UI in hot reload contro il gateway in Docker
cd services/web && bun install && bun run dev
```

Su Git Bash (Windows), quando si usa `docker compose exec` con path assoluti, va anteposto `MSYS_NO_PATHCONV=1`.

## Struttura

```text
docker-compose.yml  .env.example
data/                      cache OpenF1 (jsonl.gz, una cartella per sessione)
services/
  replayer/                download + adapter + replay
  spark-stream/            job.py (query Spark) + strategy.py (logica pura, testabile)
  commentator/             main.py (ruoli commentary/engineer, breaker) + tools.py + prompts.py
  geo/                     georeferenziazione + scena 3D (OSM, satellite, rilievo)
  tts/                     voce della telecronaca (Piper)
  gateway/                 index.ts (Bun) + ghost.ts + Dockerfile multi-stage che compila la UI
  web/                     React: Tower, Track3D + scene3d, TrackMap, Hud, PitSim, LapChart, Chat, strategy, sun
  logstash/pipeline/       kafka-to-es.conf
  setup/                   topics.sh, es.sh (index template), kibana.sh (data view)
```
