# HANDOFF — PitWall AI

Stato al **2026-10-02**. Per architettura, avvio e demo vedi [README.md](README.md); per il ruolo di ogni servizio vedi [SERVIZI.md](SERVIZI.md). Qui ci sono solo lo stato, le decisioni prese e il lavoro che resta.

## Stato: tutto funzionante e verificato end-to-end (senza LLM su questo PC)

| Pezzo | Stato | Come è stato verificato |
|---|---|---|
| replayer | ✅ | Cache Monza 2024 in `data/9590`. Selftest ok. |
| Kafka, kafka-init, kafka-ui | ✅ | 14 topic (compreso `f1.audio`). `f1.drivers` è compacted. |
| spark-stream | ✅ | Insights ed eventi, compreso il nuovo `battle` (zona DRS). Il degrado esclude il primo giro. Selftest `strategy.py` ok. |
| geo | ✅ | Monza: errore di allineamento 2,1 m, scala 0,0998 m per unità, 11 curve con nome OSM, 3379 edifici, 45 boschi. 53 giri calcolati correttamente. Selftest ICP ok. |
| commentator ed engineer | ✅ | Testati con LLM ieri; oggi in modalità template, Ollama spento. Selftest ok. |
| tts | ✅ | Un wav da 612 KB generato da una telecronaca reale e servito da `/api/audio`. Selftest con sintesi vera nella build. |
| gateway | ✅ | Ghost e delta (`bun test` ok), telemetria in conflation, proxy verso geo e tts. |
| UI | ✅ | Screenshot verificati: desktop 1440×900, mobile 412 px, follow, onboard, elicottero, 3D col satellite. Più `bun test` (strategia, sole). |
| Logstash → ES → Kibana | ✅ (parziale) | Indici popolati e data view creati. **Mancano le dashboard Kibana.** |

## Cosa è stato fatto nell'iterazione 2
- **Layout:** classifica a sinistra a tutta altezza (20 righe senza scroll), mappa grande a destra, deck in basso. La timeline è stata rimossa su richiesta: poco utile.
- **Identità visiva:** il colore è un'informazione. Il giallo lavagna dei box è l'unico colore d'interazione; viola e verde hanno il significato del cronometraggio. Font Barlow e Barlow Condensed installati localmente.
- **Follow:** click sulla riga o sull'auto in 3D; secondo click o `Esc` per uscire.
- **Regia camera:** sequenza inseguimento → bordo pista → onboard → elicottero → bordo pista → carrellata, con stacchi netti. Si può anche fissare un'inquadratura. La camera non scende mai sotto il terreno; in onboard l'auto seguita viene nascosta.
- **Scena 3D reale** dal servizio `geo`, più tribune, box, gantry, cordoli e cartelli delle curve generati da codice.
- **Funzioni:** "Box ora?", battle radar, HUD onboard, ghost e delta, arrivo previsto, sole reale, pioggia, voce.

## Iterazione 3 (2026-10-02)

- **Tribune:** erano ruotate di 90° (`rotation.y = yaw - π/2`). Ora sono parallele alla pista, con i gradoni verso l'esterno. `clearOfTrack()` scarta tribune e box troppo vicini al tracciato, su qualsiasi circuito.
- **Auto:** F1 generata da codice in `makeCar` (scene3d.ts): muso, pance, cofano con airbox e pinna, halo, ali con paratie, numero di gara. Il fianco delle gomme ha il colore della mescola live. Geometrie condivise tra le auto. In onboard la camera è T-cam sopra l'airbox.
- **Voce:**
  - `tts` ha due motori (`TTS_ENGINE`): Piper (CPU, voce italiana e inglese) e Chatterbox Multilingual (GPU, tramite `docker-compose.gpu.yml`);
  - il testo è diviso per lingua (`lang_of`, `segments`);
  - latest-wins: legge solo la frase più recente;
  - la UI interrompe l'audio vecchio e il sottopancia mostra il testo in onda.
  
  Verificato su Piper: 36 telecronache e 36 audio, nessun ritardo.
- **Commentator:** telecronaca a template di default (`COMMENTARY_LLM=false`), niente più "(era P..)", traduzione in italiano della direzione gara (`race_control_it`, testata).
- **Cambio pista:** automatico. Imola (9515) verificata: errore 1,9 m, 63 giri, curve con nome. `replay.ps1 -List` elenca le gare.
- **Script:** il flag `-GPU` (Ollama più Chatterbox) sostituisce `-AI`.

### Da provare sul PC di casa (RTX 4070 Super)
1. Installa Docker Desktop (con il supporto GPU WSL2), clona il repo e copia la cartella `data/` dal portatile, così si risparmia download e il blocco di OpenF1 durante le sessioni live.
2. `.\start.ps1 -GPU`. La prima volta Chatterbox scarica i pesi (~2 GB) nel volume `hf-cache`, e Ollama scarica `MODEL` (in `.env` metti `qwen3:8b`).
3. Ascolta la voce. Se vuoi un timbro diverso, metti `voices/telecronista.wav` (10 secondi). Se è troppo enfatica o troppo piatta, regola `TTS_EXAGGERATION` in `docker-compose.gpu.yml` (0,3–0,9).
4. Verifica che `qwen3:8b` rispetti `think=false`: l'engineer deve rispondere in pochi secondi. Se pensa troppo, torna a `qwen3:4b-instruct`.
5. Accesso dal portatile: Tailscale su entrambi i PC, poi `http://<pc-casa>:3000` (vedi README).

## Decisioni prese (e perché)
- **Replay invece del live:** il live OpenF1 è a pagamento. Per collegarlo basta un altro adapter che scriva sugli stessi topic.
- **Modello `qwen3:4b-instruct`** su GPU da 4 GB. `qwen3:4b` è diventato *thinking* e genera migliaia di token; `llama3.2:3b` si inventa i fatti. Con più VRAM: `qwen3:8b`.
- **Kafka 3.9 e non 4.x**, per la compatibilità con kafkajs.
- **Georeferenziazione in due stadi.**
  - Una ricerca globale con correlazione FFT su ogni rotazione evita i minimi locali: le raceway OSM comprendono anche ovale e altri tracciati.
  - Poi un ICP "trimmed": prima rigido (scala fissa a 0,1, perché le unità F1 sono decimetri), poi con la scala limitata a ±10%. Senza limite l'ICP rimpicciolisce la pista per farla entrare nell'ovale.
- **Giri di gara:** `ceil(305 km / lunghezza - 0,1)`. Il tracciato MultiViewer è circa l'1% più corto del reale.
- **Esri World Imagery per il satellite.** Scelto dall'utente; l'attribuzione è mostrata nella UI. La licenza per la cache offline è una zona grigia: per un uso pubblico andrebbe rivista.
- **Euristiche marcate `ponytail:`:** probabilità di sosta, undercut, arrivo previsto (modello lineare, degrado limitato a 3 s).

## Modalità senza LLM (attiva ora)
`docker compose up -d` esclude Ollama (profilo `ai`). La telecronaca è a template (e la voce la legge comunque); l'engineer risponde con `prompts.offline_answer()`. Sul PC potente: `docker compose --profile ai up -d`.

## Problemi noti / attenzione
1. **OpenF1 durante le sessioni live** blocca tutte le richieste non autenticate, storico compreso. Le sessioni già in `data/` funzionano; una sessione nuova va scaricata fuori dagli orari di gara.
2. **I server Overpass** sono spesso in 504. `geo` prova 3 mirror per 3 giri e mette in cache ogni risposta (`data/<sessione>/osm_*.json`, `tiles/`).
3. **RAM:** Docker ha ~7,4 GB. Per sviluppare accendi solo i servizi necessari.
4. **Riavviare il replay richiede un reset dei volumi** (`kafka`, `spark-checkpoints`, `es`; vedi README).
5. **Fine riga:** gli script modificati da Python su Windows diventavano CRLF e `sh` nel container falliva (kafka-init bloccava tutti i servizi dipendenti). Ora c'è `.gitattributes` con `eol=lf`.
6. **Git Bash:** per `docker compose exec ... /opt/...` serve `MSYS_NO_PATHCONV=1`.
7. **Screenshot automatici:** con Bun l'avvio di Edge headless va in timeout; con Node funziona (`playwright-core`, `channel: "msedge"`).

## Da fare (in ordine di priorità)
1. **Provare tutto con l'LLM sul PC potente** (`--profile ai`), in particolare la regia con la voce e le risposte dell'engineer.
2. **Dashboard Kibana:** crearle dai data view, esportarle in `services/kibana/dashboards.ndjson` e importarle in `services/setup/kibana.sh`.
3. **Facoltativi:**
   - bot Telegram (`/follow`, `/ask` sullo stesso request-reply);
   - trascrizione dei team radio con faster-whisper su CPU;
   - modello MLlib per la probabilità di sosta;
   - selettore della sessione dalla UI.

## File chiave
- `services/geo/main.py`: `coarse()` (FFT), `icp()` + `umeyama()`, `georef()`, `sample_tiles()`.
- `services/web/src/scene3d.ts`: costruttori della scena (terreno, pista, cordoli, gantry, tribune, edifici, alberi).
- `services/web/src/Track3D.tsx`: loop di rendering, regia camera, sole, ghost, duelli.
- `services/web/src/strategy.ts`: `pitSim`, `battles`, `predictedOrder`, `neutralization`.
- `services/gateway/ghost.ts`: ghost lap e delta.
- `services/tts/main.py`, `services/spark-stream/strategy.py`, `services/commentator/{main,tools,prompts}.py`.
