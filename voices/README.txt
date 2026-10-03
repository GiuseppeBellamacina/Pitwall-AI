Commentator voice (Chatterbox on GPU only, .\start.ps1 -GPU)

Can it speak like me?
  Yes. Chatterbox does zero-shot voice cloning: with a reference clip it reproduces the timbre, the
  pitch range and (partly) the speaking style of that voice, for every commentary line. Without the
  file it uses its built-in default voice. It is not a perfect copy: expect "similar", not "identical".

How
  1. Record about 10 seconds (6 to 15 is fine, longer does not help) and save it as:
         voices/telecronista.wav
     (WAV, mono or stereo, any sample rate, 16-bit. If you have mp3/m4a: ffmpeg -i in.m4a -ac 1 telecronista.wav)
  2. That is all: any .wav in voices/ is used (telecronista.wav first, otherwise the first one found), picked up
     at start and also while running, from the next commentary line. The tts log says "reference voice: ...".
  3. If the tone is too flat or too shouty, tune TTS_EXAGGERATION in .env (0.3 flat ... 0.9 emphatic, default 0.7)
     and run `docker compose up -d tts`.

What to say (read it aloud, naturally, as if commenting a race)
  Speak ITALIAN: the accent of the reference leaks into the output, so an English clip makes the Italian
  sound English (this is the "ingleseggiante" effect). Something like:

     "Partenza perfetta di Leclerc, che si porta subito in testa. Verstappen è a un secondo,
      attenzione alla zona DRS: sorpasso alla prima curva! Bandiera verde, si riparte, che gara!"

  Tips for a clean clip:
  - one speaker only, no music, no TV, no echo (a quiet room, phone 20 cm from the mouth);
  - no long pauses at the start or end, no coughs, no clipping (do not shout into the mic);
  - the energy you record is the energy you get: speak with the lively tone of a commentator, not flat;
  - normal speed, complete sentences, ending with the voice dropping, not cut mid-word.

Other voices
  Any clean clip works (a friend, an actor, a public-domain LibriVox audiobook). Only clone voices you have
  the right to use. Chatterbox adds an inaudible watermark to its output.

Pronunciation
  Acronyms and English words (DRS, undercut, safety car, ...) are respelled phonetically before synthesis:
  see PRONUNCIATION in services/tts/main.py to add or change entries.
