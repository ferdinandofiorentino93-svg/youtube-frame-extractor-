# YouTube Frame Extractor

Applicazione web in italiano per estrarre immagini da un video YouTube e scaricarle in un archivio ZIP, mantenendo l'ordine cronologico.

## Funzioni

- Incolla un link youtube.com o youtu.be, se il video è accessibile al server.\n- In alternativa, carica direttamente un file video dal telefono o dal computer (MP4, MOV, MKV, WEBM o AVI; limite 400 MB sul piano Render gratuito).
- Estrai un fotogramma ogni intervallo configurabile (da 0,25 a 60 secondi), oppure tutti i fotogrammi.
- Scegli JPG o PNG.
- Scarica un archivio ZIP con file numerati in ordine cronologico.
- Il file manifest.csv riporta numero progressivo e timestamp di ciascuna immagine.
- Limite predefinito: 20.000 fotogrammi e video fino a 4 ore. I file caricati direttamente hanno un limite di 400 MB sul piano Render gratuito.

## Avvio rapido con Docker (consigliato)

Installa Docker Desktop, scarica il progetto e apri un terminale nella cartella. Esegui:

    docker compose up --build

Apri poi http://localhost:8000 nel browser. Per fermare l'app:

    docker compose down

La porta è associata a 127.0.0.1, quindi l'app è raggiungibile solo dal computer locale per impostazione predefinita.

## Avvio senza Docker

Requisiti: Python 3.10+ e FFmpeg installato e disponibile nel PATH.

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    uvicorn app:app --host 127.0.0.1 --port 8000

Su Windows PowerShell, attiva l'ambiente con .venv\Scripts\Activate.ps1.

## Test automatici

    python -m pip install -r requirements.txt pytest
    python -m pytest -q

GitHub Actions esegue i test automaticamente a ogni push e pull request.

## Limiti e uso responsabile

- Il recupero tramite link YouTube funziona solo quando YouTube consente l'accesso al server: verifiche anti-bot e altri controlli possono impedirlo anche se il video è visibile nell'app YouTube. In alternativa, usa il file video originale o un file che hai diritto di trattare.
- Non è previsto un sistema per aggirare login, DRM o altre restrizioni.
- Scarica o tratta soltanto video e contenuti per i quali hai i diritti o un'autorizzazione adeguata. Rispetta le condizioni di YouTube e la normativa applicabile nel tuo Paese.
- L'estrazione di tutti i fotogrammi può produrre archivi molto grandi. La modalità a intervalli è consigliata per video lunghi.
- L'elaborazione avviene sul computer/server su cui gira l'app; i file temporanei vengono eliminati al termine della richiesta.
- Il progetto usa yt-dlp con il gruppo di dipendenze predefinito (che include yt-dlp-ejs), Deno e FFmpeg. Il Dockerfile installa Deno come runtime JavaScript richiesto dal sistema EJS di yt-dlp. Il supporto ai siti video può cambiare: mantieni aggiornate le dipendenze.

La route `/health` mostra lo stato di yt-dlp, Deno e FFmpeg. Se YouTube richiede un controllo aggiuntivo, un PO Token o una verifica dell'account, l'app mostra un messaggio diagnostico: non tenta di aggirare login, DRM o restrizioni del contenuto.
