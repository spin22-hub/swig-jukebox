#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SWIG Jukebox - il jukebox social dello SWIG (The Black Hole), Vomero, Napoli.

Gira sul Mac del locale. I clienti inquadrano il QR, cercano un brano su
Spotify e lo mettono in coda; i brani più votati passano prima. Quando la
coda è vuota continua a suonare la playlist che hai fatto partire in Spotify.

Usa solo la libreria standard di Python (3.8 o successivo).
"""

import array
import base64
import hashlib
import http.client
import io
import json
import logging
import logging.handlers
import math
import os
import platform
import random
import re
import secrets
import shutil
import signal
import ssl
import subprocess
import sys
import tarfile
import struct
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import wave
import zipfile
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSIONE = "1.22"

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("SWIG_JUKEBOX_DATA") or APP_DIR
STATIC_DIR = os.path.join(APP_DIR, "static")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
STATO_PATH = os.path.join(DATA_DIR, "stato.json")
LOG_PATH = os.path.join(DATA_DIR, "jukebox.log")

API_BASE = os.environ.get("SPOTIFY_API_BASE", "https://api.spotify.com/v1").rstrip("/")
ACCOUNTS_BASE = os.environ.get("SPOTIFY_ACCOUNTS_BASE", "https://accounts.spotify.com").rstrip("/")
SCOPES = ("user-read-playback-state user-modify-playback-state user-read-currently-playing "
          "playlist-read-private playlist-read-collaborative playlist-modify-private playlist-modify-public")
SCOPI_PLAYLIST = ("playlist-read-private", "playlist-modify-private")
# Il sito che può usare il jukebox dal browser dei clienti (menù con player e sezione Musica)
ORIGINI_SITO = ("https://www.swigbar.net", "https://swigbar.net")
API_PER_IL_SITO = ("/api/stato", "/api/schermo", "/api/cerca", "/api/richiedi", "/api/vota", "/api/ritira", "/api/evento", "/api/premio",
                   "/api/dj", "/api/nome", "/api/io", "/api/chat", "/api/chat/scrivi", "/api/chat/rapido",
                   "/api/chat/presenza", "/api/chat/staff")
# Lo stato pubblicato dal gestionale sul sito: regole del jukebox (e menù, letto dal sito)
STATO_SITO = "https://www.swigbar.net/stato.json"
# Aggiornamenti (dalla 1.9): il sito pubblica jukebox/versione.json e il pacchetto (tar.gz in base64, con lo sha256 in
# versione.json). Il jukebox controlla ogni 30 minuti; si aggiorna solo quando dalla gestione si preme «Aggiorna».
AGGIORNAMENTI_SITO = "https://www.swigbar.net/jukebox/versione.json"
# 1.20 (Spin, 22/11): aggiornamenti anche da GitHub (archivio privato spin22-hub/swig-jukebox, cartella jukebox/ con
# versione.json e il pacchetto tar.gz). Serve la chiave di sola lettura, incollata una volta nella gestione. Con GitHub,
# di mattina (7-16), a locale chiuso e senza musica, il jukebox si aggiorna da solo; se una versione non parte torna
# da solo quella di prima (il guardiano della 1.9) e quella versione non si riprova da sola.
GITHUB_REPO = os.environ.get("SWIG_GITHUB_REPO", "spin22-hub/swig-jukebox")
GITHUB_API = os.environ.get("SWIG_GITHUB_API", "https://api.github.com") + "/repos/%s/contents/%s?ref=main"
ORE_AGG_AUTO = (7, 16)
CARTELLA_AGG = os.path.join(DATA_DIR, "aggiornamento")
PID_PATH = os.path.join(DATA_DIR, "jukebox.pid")
PACCHETTO_MAX = 8 * 1024 * 1024
# nomi che un pacchetto non può contenere: sono dati del locale, non programma
NOMI_DATI = ("config.json", "stato.json", "jukebox.log", "avvio.log", "jukebox.pid", "aggiornamento", "annunci", "jingle", "voci")
REGOLE_REMOTE = ("max_attesa_per_ospite", "minuti_tra_richieste", "ore_senza_ripetizioni", "durata_max_minuti",
                 "max_coda", "solo_con_musica", "blocca_espliciti", "lista_nera", "bannati_artista", "frasi_bannati",
                 "ia_simili", "ia_descrizione", "dediche", "classifica_dj", "punti_dj", "canzoni_senza_conto", "livelli")
NOME_PLAYLIST_RICHIESTE = "SWIG · Richieste dei clienti"
DESCRIZIONE_PLAYLIST_RICHIESTE = ("I brani chiesti dai clienti al jukebox dello SWIG che non sono nella playlist "
                                  "principale. La aggiorna il jukebox da solo.")
NOME_PLAYLIST_BANNATI = "SWIG · Bannati"
DESCRIZIONE_PLAYLIST_BANNATI = ("I brani che allo SWIG non si possono chiedere: aggiungili qui e il jukebox "
                                "li rifiuta con una battuta.")
# Le risposte a chi chiede un brano bannato. {brano} e {artista} diventano il titolo e l'artista.
FRASI_BANNATI = [
    "Bannato! «{brano}» è finito nel buco nero dello SWIG e da lì non torna niente.",
    "«{brano}»? Allo SWIG ha il Daspo: non entra neanche col biglietto.",
    "Richiesta respinta. Il jukebox ha fatto finta di non sentire.",
    "Bannato. Ordina uno shot e ripensaci.",
    "Il DJ ha letto la richiesta e si è dovuto sedere. Prova con un altro brano.",
    "{artista} qui dentro? Neanche per scherzo. Scegli un altro pezzo.",
    "Questo lo ascolti a casa, con le cuffie. Qui no.",
    "Bel tentativo. Bannato.",
    "Nun se pò fà. «{brano}» allo SWIG è vietato.",
    "Il jukebox ha alzato un sopracciglio. Prova con un altro brano.",
    "«{brano}» è sulla lista nera dello SWIG. Non chiedere perché.",
    "Il Vomero non è pronto per questo. Bannato.",
    "Errore 404: voglia di ascoltarlo non trovata. Scegli un altro brano.",
    "Ma veramente? Bannato con affetto.",
    "Il buttafuori del jukebox ha detto di no. E il buttafuori ha sempre ragione.",
    "Richiesta respinta con perdite. Riprova con qualcosa di meglio.",
]
# Brani simili ai bannati: li giudica Claude (serve una chiave dell'API di Anthropic nella gestione)
IA_BASE = os.environ.get("SWIG_IA_BASE", "https://api.anthropic.com").rstrip("/")
IA_MODELLO = os.environ.get("SWIG_IA_MODELLO", "claude-haiku-5-5")
FRASI_SIMILI = [
    "«{brano}» somiglia troppo a roba bannata. L'intelligenza artificiale dello SWIG ha detto di no.",
    "Non è nella lista nera, ma ci assomiglia parecchio. Bannato per somiglianza.",
    "Il jukebox ha fiutato aria di bannato: {artista} stasera resta fuori.",
    "Parente stretto di un brano bannato. Allo SWIG i parenti non entrano.",
]
# Paese per ricerche e brani ("from_token" vorrebbe un permesso in più che non chiediamo)
MERCATO = "IT"

# Quanti secondi prima della fine del brano in corso mandiamo a Spotify la
# prossima richiesta. Abbastanza presto da non perdere il passaggio, abbastanza
# tardi da lasciare il tempo ai voti.
ANTICIPO_S = int(os.environ.get("SWIG_ANTICIPO_S", "60"))
# Se Spotify dice "in riproduzione" ma il brano non va avanti per tanti secondi, è bloccato:
# il jukebox lo fa ripartire (o passa al brano dopo, se era quasi alla fine).
FERMO_S = int(os.environ.get("SWIG_FERMO_S", "7"))

# Annunci col megafono (1.11): la voce italiana del Mac (comando «say»), passata in un effetto megafono
# (banda stretta, saturazione, eco di tromba) con fischio e sirena prima. Escono dalle casse del Mac
# (afplay) mentre Spotify si abbassa (o va in pausa) e il testo compare sulle TV.
SAY_CMD = os.environ.get("SWIG_SAY_CMD") or "/usr/bin/say"
SUONA_CMD = os.environ.get("SWIG_SUONA_CMD") or "/usr/bin/afplay"
ANNUNCI_DIR = os.path.join(DATA_DIR, "annunci")
ANNUNCIO_MAX = 220
ANNUNCI_ABBASSA = 0.2        # la musica scende al 20% del volume durante l'annuncio
VOCI_PREFERITE = ("Luca", "Alice", "Federica", "Paola")
EFFETTO = "megafono-1|pronuncia-2"  # cambia se cambia l'effetto o la pronuncia: gli annunci già pronti si rifanno
# a che ora chiude lo SWIG la notte dopo ogni serata (0 = lunedì), come sul sito. Nuova ordinanza (21/11/2026):
# da domenica a giovedì 0:30, venerdì 1:30, sabato 2:30. Dalla 1.15 il jukebox li rilegge dal sito (stato.json «orari.chiude»).
CHIUSURA = {0: (0, 30), 1: (0, 30), 2: (0, 30), 3: (0, 30), 4: (1, 30), 5: (2, 30), 6: (0, 30)}
APRE = [19, 0]  # 1.16: apertura (dal sito, «orari.apre»)
# 1.17 (Spin, 21/11/2026): voce sopra la musica come in radio. Quanto scende la musica mentre parla la voce.
ABBASSA_LIVELLI = {"leggero": 0.5, "medio": 0.35, "forte": 0.2}
RADIO_FINE_S = 10   # gli interventi della radio finiscono circa 10 secondi prima della fine del brano
RICHIESTA_DOPO_S = 4  # la voce sulle richieste parte quando il brano suona già da 4 secondi
# 1.18 (21/11/2026, sabato sera: Spotify ha fermato il jukebox per 10 minuti): meno chiamate a Spotify
CALMA_S = 300          # dopo un blocco di Spotify, per 5 minuti si riparte piano
RICERCHE_MINUTO = 40   # ricerche dei clienti su Spotify al minuto per tutto il locale (prima 150)
ANNUNCI_PREDEFINITI = [
    {"id": "hh-quasi", "quando": "20:15", "giorni": "1234567", "attivo": True,
     "testo": "Attenzione, attenzione! Ultimo quarto d'ora di happy hour. Shot meno un euro, cocktail meno due euro. Muovetevi al banco!"},
    {"id": "hh-fine", "quando": "20:30", "giorni": "1234567", "attivo": True,
     "testo": "Happy hour finito. La serata no. Da adesso si beve a prezzo pieno."},
    {"id": "ultimo-giro", "quando": "chiusura-15", "giorni": "1234567", "attivo": True,
     "testo": "Ultimo giro! Un quarto d'ora alla chiusura: chi deve ordinare, ordini adesso."},
    {"id": "chiusura", "quando": "chiusura", "giorni": "1234567", "attivo": True,
     "testo": "Lo SWIG chiude. Grazie a tutti e tornate presto. Chi guida, non beve."},
]
FRASI_ANNUNCI = [
    "Attenzione, attenzione! Ultimo giro al banco!",
    "Il jukebox è aperto: scegliete voi la prossima canzone da swigbar.net!",
    "Qualcuno ha dimenticato qualcosa al bancone. Passate a riprenderlo.",
    "Stasera comanda la musica: chiedete la vostra canzone dal telefono!",
]


# SWIG Radio (1.13): la musica come una radio. La voce è chiara (stile «radio»: equalizzazione e compressione da
# trasmissione, niente distorsione), con una sigla o uno stacco musicale prima; il megafono resta come scelta.
# Ogni N brani della playlist, sopra l'inizio del brano che si abbassa, un intervento: jingle, promozione o informazione.
VOCE_SISTEMA = "__sistema__"           # «say» senza -v: la voce di sistema del Mac (anche una voce Siri)
JINGLE_DIR = os.path.join(DATA_DIR, "jingle")
JINGLE_MAX = 15 * 1024 * 1024
JINGLE_EST = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".wav": "audio/wav", ".aif": "audio/aiff", ".aiff": "audio/aiff"}
HAPPY_HOUR = (19 * 60, 20 * 60 + 30)   # come sul sito: 19:00-20:30
RADIO_GIRO_TIPI = ["jingle", "promo", "jingle", "info"]
RADIO_PREDEFINITI = [
    {"id": "j1", "tipo": "jingle", "quando": "sempre", "attivo": True, "testo": "Stai ascoltando SWIG Radio. Dal Vomero, la musica la scegli tu."},
    {"id": "j2", "tipo": "jingle", "quando": "sempre", "attivo": True, "testo": "SWIG Radio. Shot, musica, e niente di serio."},
    {"id": "j3", "tipo": "jingle", "quando": "sempre", "attivo": True, "testo": "Questa è SWIG Radio, la radio dello SWIG Shot Bar."},
    {"id": "p1", "tipo": "promo", "quando": "happy", "attivo": True, "testo": "È happy hour fino alle venti e trenta: shot a un euro in meno, cocktail a due euro in meno."},
    {"id": "p2", "tipo": "promo", "quando": "sempre", "attivo": True, "testo": "Seguite SWIG Radio su Spotify: la nostra musica, anche a casa."},
    {"id": "p3", "tipo": "promo", "quando": "sempre", "attivo": True, "testo": "Seguiteci su Instagram: swig punto bar."},
    {"id": "i1", "tipo": "info", "quando": "sempre", "attivo": True, "testo": "Il jukebox è aperto: scegliete la prossima canzone da swigbar punto net."},
    {"id": "i2", "tipo": "info", "quando": "sempre", "attivo": True, "testo": "Su swigbar punto net c'è Strati, il gioco degli shot a strati. Chi fa il record stasera?"},
    {"id": "i3", "tipo": "info", "quando": "sempre", "attivo": True, "testo": "In testa alla classifica DJ di stasera c'è {dj}, con {punti} punti. Chi fa di meglio?"},
    {"id": "i4", "tipo": "info", "quando": "sempre", "attivo": True, "testo": "Vi piace lo SWIG? Lasciateci una recensione su Google: per noi vale tantissimo."},
]


def radiofonica(x, sr):
    """Voce da radio: taglio dei bassi, meno rimbombo, più presenza e aria, compressore e limitatore morbido."""
    for tipo, f, q, db in (("alto", 85, 0.707, 0), ("picco", 300, 1.0, -2.5), ("picco", 3200, 0.9, 3.5), ("picco", min(9000, sr * 0.4), 0.7, 2.0)):
        x = biquad(x, *filtro(tipo, f, sr, q, db))
    x = normalizza(x, 0.9)
    soglia = 10 ** (-18 / 20.0)
    att, ril = math.exp(-1.0 / (0.005 * sr)), math.exp(-1.0 / (0.15 * sr))
    env, out = 0.0, [0.0] * len(x)
    for i, v in enumerate(x):
        a = abs(v)
        env = att * env + (1 - att) * a if a > env else ril * env + (1 - ril) * a
        out[i] = v if env <= soglia else v * (soglia * (env / soglia) ** (1 / 3.0)) / env
    out = normalizza(out, 0.95)
    th = math.tanh(1.3)
    return [math.tanh(1.3 * v) / th for v in out]


def nota(sr, f, durata, tau, livello=1.0):
    """Una nota di synth morbido: armoniche 1-2-3, due voci appena stonate (chorus), attacco breve e coda esponenziale."""
    n = int(sr * durata)
    out = [0.0] * n
    w = [2 * math.pi * f * k / sr for k in (1, 2, 3)]
    w2 = 2 * math.pi * f * 1.0035 / sr
    for i in range(n):
        tt = i / float(sr)
        inv = min(1.0, tt / 0.006) * math.exp(-tt / tau)
        out[i] = inv * livello * (0.55 * math.sin(w[0] * i) + 0.18 * math.sin(w[1] * i) + 0.07 * math.sin(w[2] * i) + 0.35 * math.sin(w2 * i))
    return out


def mescola(base, pezzo, inizio, guadagno=1.0):
    fine = inizio + len(pezzo)
    if fine > len(base):
        base.extend([0.0] * (fine - len(base)))
    for i, v in enumerate(pezzo):
        base[inizio + i] += v * guadagno
    return base


def eco(x, sr, ritardo=0.19, ritorno=0.33, volte=3):
    d = int(sr * ritardo)
    out = list(x) + [0.0] * (d * volte)
    for k in range(1, volte + 1):
        g = ritorno ** k
        for i, v in enumerate(x):
            out[i + d * k] += v * g
    return out


_SIGLE = {}


def sigla_radio(sr, tipo):
    """«sigla»: soffio che sale e arpeggio in mi maggiore con eco (circa 2 secondi); «stacco»: due note veloci."""
    k = (sr, tipo)
    if k not in _SIGLE:
        if tipo == "sigla":
            out = [0.0] * int(sr * 0.5)
            r = random.Random(3)
            n = int(sr * 0.45)
            soffio, y = [], 0.0
            for i in range(n):
                p = i / float(n)
                a = 0.02 + 0.5 * p
                y += a * (r.uniform(-1, 1) - y)
                soffio.append(y * (p ** 1.5) * 0.35)
            mescola(out, soffio, 0)
            for j, f in enumerate((659.26, 830.61, 987.77, 1318.51)):
                mescola(out, nota(sr, f, 0.6, 0.18, 0.5), int(sr * (0.35 + 0.1 * j)))
            for f in (659.26, 830.61, 987.77):
                mescola(out, nota(sr, f, 1.6, 0.6, 0.32), int(sr * 0.78))
        else:
            out = [0.0]
            mescola(out, nota(sr, 987.77, 0.5, 0.15, 0.55), 0)
            mescola(out, nota(sr, 1318.51, 0.7, 0.22, 0.55), int(sr * 0.09))
        _SIGLE[k] = normalizza(eco(out, sr), 0.8)
    return _SIGLE[k]


def monta_radio(voce, sr, sirena=True):
    """Annuncio da radio: sigla (o stacco, o niente) e voce chiara che entra sulla coda della sigla."""
    v = radiofonica(taglia_silenzi(voce), sr)
    if sirena == "corta":
        s, entra = sigla_radio(sr, "stacco"), 0.38
    elif sirena:
        s, entra = sigla_radio(sr, "sigla"), 1.0
    else:
        s, entra = [], 0.05
    out = mescola([0.0] * int(sr * entra), [x * 0.6 for x in s], 0)
    # sotto la voce la sigla si abbassa
    i0 = int(sr * entra)
    for i in range(i0, len(out)):
        out[i] *= 0.45
    mescola(out, v, i0)
    out.extend([0.0] * int(sr * 0.2))
    return normalizza(out, 0.95)


# Voci da speaker (1.14): voci neurali gratuite che girano sul Mac senza internet e senza abbonamento.
# Il motore è sherpa-onnx 1.13.8 (l'ultimo con espeak-ng dentro: dalla 2.0 non c'è più), preso da PyPI scegliendo il
# pacchetto giusto per questo Python e questo Mac e controllato con lo sha256 di PyPI; le voci vengono dalla pagina
# dei modelli di sherpa-onnx su GitHub. Tutto nella cartella «voci»; la voce la fa voce_neurale.py in un processo a parte.
VOCI_DIR = os.path.join(DATA_DIR, "voci")
VOCE_NEURALE_PY = os.path.join(APP_DIR, "voce_neurale.py")
MOTORE_VOCI = ("sherpa-onnx", "sherpa-onnx-core", "1.13.8")
PYPI_URL = os.environ.get("SWIG_PYPI_URL") or "https://pypi.org/pypi"
MODELLI_URL = os.environ.get("SWIG_MODELLI_URL") or "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models"
MODELLI_VOCE = {
    "kokoro": {"archivio": "kokoro-int8-multi-lang-v1_0", "tipo": "kokoro", "mb": 132},
    "paola": {"archivio": "vits-piper-it_IT-paola-medium", "tipo": "vits", "mb": 67},
}
VOCI_NEURALI = [
    {"id": "sara", "nome": "Sara", "modello": "kokoro", "sid": 35, "descr": "donna, la voce dello SWIG"},
    {"id": "nicola", "nome": "Nicola", "modello": "kokoro", "sid": 36, "descr": "uomo, con un po' di accento straniero"},
    {"id": "paola", "nome": "Paola", "modello": "paola", "sid": 0, "descr": "donna, la più veloce da preparare"},
]
PREFISSO_NEURALE = "neurale:"
MODELLO_MAX = 450 * 1024 * 1024
MOTORE_MB = 13
# le parole inglesi scritte come si dicono (le voci neurali le leggerebbero all'italiana)
PRONUNCE_NEURALI = [
    (r"(?i)\bhappy hour\b", "èppi àuer"),
    (r"(?i)\bswig\b", "Swig"),  # 1.16: con la pronuncia italiana «Swig» è una sillaba sola («Suìgh» diventava «su-ìg»)
    (r"(?i)\bjukebox\b", "giùcbox"),
    (r"\bDJ\b", "dìgei"),
    (r"(?i)\bshot\b", "sciòt"),
    (r"(?i)\bcocktail\b", "còcteil"),
]


def rispella_neurale(testo):
    for a, b in PRONUNCE_NEURALI:
        testo = re.sub(a, b, testo)
    return testo


def voce_neurale_info(vid):
    vid = (vid or "")[len(PREFISSO_NEURALE):] if (vid or "").startswith(PREFISSO_NEURALE) else (vid or "")
    return next((v for v in VOCI_NEURALI if v["id"] == vid), None)


def cartella_motore():
    return os.path.join(VOCI_DIR, "motore-%s-py%d%d" % (MOTORE_VOCI[2], sys.version_info[0], sys.version_info[1]))


def cartella_modello(mid):
    return os.path.join(VOCI_DIR, "modelli", MODELLI_VOCE[mid]["archivio"])


def glob_onnx(c):
    return [n for n in (os.listdir(c) if os.path.isdir(c) else []) if n.endswith(".onnx")]


def cartella_pronta(c):
    return os.path.isfile(os.path.join(c, ".pronto"))


def wheel_adatto(nome):
    """Il pacchetto (wheel) di PyPI va bene per questo Python e per questo computer?"""
    if not nome.endswith(".whl"):
        return False
    parti = nome[:-4].split("-")
    if len(parti) < 5:
        return False
    py, abi, piatt = parti[-3], parti[-2], parti[-1]
    cp = "cp%d%d" % sys.version_info[:2]
    if py not in (cp, "py3", "py2.py3") or abi not in (cp, "none", "abi3"):
        return False
    macchina = platform.machine().lower()
    for p in piatt.split("."):
        if sys.platform == "darwin":
            m = re.match(r"^macosx_(\d+)_(\d+)_(\w+)$", p)
            if not m:
                continue
            v = (platform.mac_ver()[0] or "10.15").split(".")
            mac = (int(v[0]), int(v[1]) if len(v) > 1 else 0)
            if (int(m.group(1)), int(m.group(2))) <= mac and m.group(3) in (macchina, "universal2"):
                return True
        elif sys.platform.startswith("linux") and "linux" in p and p.endswith("_" + macchina):
            return True
    return False


def scarica_file(url, dest, ctx, avanti=None, massimo=MODELLO_MAX, sha256=None):
    """Scarica un file a pezzi (con l'avanzamento in percentuale) e, se c'è, controlla lo sha256."""
    req = urllib.request.Request(url, headers={"User-Agent": "SWIG-Jukebox/" + VERSIONE})
    h = hashlib.sha256()
    parte = dest + ".parte"
    try:
        with urllib.request.urlopen(req, timeout=60, context=ctx) as r, open(parte, "wb") as out:
            tot = int(r.headers.get("Content-Length") or 0)
            if tot > massimo:
                raise Errore("Il file da scaricare è troppo grande")
            letti = 0
            while True:
                b = r.read(256 * 1024)
                if not b:
                    break
                letti += len(b)
                if letti > massimo:
                    raise Errore("Il file da scaricare è troppo grande")
                h.update(b)
                out.write(b)
                if avanti and tot:
                    avanti(100.0 * letti / tot)
        if tot and letti != tot:
            raise Errore("Scaricamento interrotto: riprova")
        if sha256 and h.hexdigest() != sha256:
            raise Errore("Il file scaricato è rovinato (sha256 diverso): riprova")
        os.replace(parte, dest)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        raise Errore("Non riesco a scaricare (%s): controlla internet e riprova" % (str(getattr(e, "reason", e))[:100] or type(e).__name__), 502)
    finally:
        if os.path.exists(parte):
            os.remove(parte)


# Aperture (1.11): a che ora si accende la serata, per Spin e Joseph (i due soci) e per avere uno storico.
# Il jukebox segna quando parte lui (il Mac acceso), quando parte la musica e il tasto «Siamo aperti» della
# gestione; ogni sera manda gli orari a Wix (collezione SwigAperture, leggibile solo dall'amministratore),
# da dove passano al gestionale (Turni › Ritardi all'apertura).
WIX_API = os.environ.get("SWIG_WIX_API", "https://www.wixapis.com").rstrip("/")
WIX_CLIENTE = "072a9d63-a040-4951-91b8-b3e3beab7c0a"
COLLEZIONE_APERTURE = "SwigAperture"
SOCI = ("Spin", "Joseph")

# Premi dei DJ (1.11): niente shot gratis, piccole funzioni del jukebox che si sbloccano con i punti DJ
# della serata. Ognuno si usa una volta a serata; usarli non toglie punti.
PREMI_DJ = [
    {"id": "salta_attesa", "nome": "Salta l'attesa", "descr": "Chiedi il prossimo brano subito, senza aspettare", "soglia": 30},
    {"id": "salta_coda", "nome": "Salta la coda", "descr": "Il tuo brano in coda passa per primo", "soglia": 60},
    {"id": "salta_brano", "nome": "Salta il brano", "descr": "Salta il brano della playlist che suona adesso", "soglia": 100},
]
PREMI_SALTO_PAUSA = 600      # tra un «Salta il brano» e l'altro (di chiunque) almeno 10 minuti
# la voce del megafono quando parte la richiesta di un cliente (una per richiesta, sempre la stessa per quella richiesta)
FRASI_RICHIESTA = [
    "{nome} vuole farvi ascoltare questa traccia.",
    "Questa la sceglie {nome}.",
    "Pezzo scelto da {nome}. Se non vi piace, prendetevela con {nome}!",
    "Al jukebox c'è {nome}. Volume su!",
]
FRASI_RICHIESTA_ANONIMA = [
    "Questa traccia l'ha scelta qualcuno di voi dal jukebox.",
    "Richiesta dal pubblico. Ascoltate.",
]
# la voce del megafono quando un DJ salta un brano (una a caso; {nome} = il nome DJ)
FRASI_SALTO = [
    "Attenzione! {nome} ha saltato il brano.",
    "{nome} ha deciso: questo brano no. Avanti il prossimo!",
    "Brano saltato da {nome}. Il DJ ha parlato.",
    "Cambio di programma: lo dice {nome}.",
]

# Giro della playlist (1.11): quando non ci sono richieste è il jukebox a scegliere il prossimo brano della
# playlist principale e a mandarlo a Spotify, uno alla volta. Ogni brano passa una volta prima di ripetersi
# (anche da una sera all'altra), lo stesso artista non torna a pochi brani di distanza, i brani chiesti e
# votati dai clienti hanno più spazio, quelli saltati meno.
GIRO_ARTISTI = 10            # niente stesso artista negli ultimi 10 brani (se si può)
GIRO_AMATI_GIORNI = 4        # un brano amato (chiesto e votato almeno 2 volte) può tornare dopo 4 giorni, anche a giro in corso
GIRO_SCALETTA = 5            # quanti brani del giro si preparano in anticipo (il sito li mostra come «Poi»)
GIRO_MIN_BRANI = 20          # con una playlist più corta il giro non serve: lascia fare a Spotify
SALTO_MARGINE_MS = 20000     # un brano cambiato più di 20 secondi prima della fine è stato saltato
GIRO_FUORI_SALTI = 4         # saltato almeno 4 volte e più spesso di quanto finisce: fuori dal giro (si riammette)

REGOLE_PREDEFINITE = {
    "richieste_aperte": True,
    "solo_con_musica": True,
    "solo_in_orario": True,
    "max_attesa_per_ospite": 2,
    "minuti_tra_richieste": 5,
    "ore_senza_ripetizioni": 3,
    "durata_max_minuti": 8,
    "blocca_espliciti": False,
    "max_coda": 30,
    "lista_nera": [],
    "bannati_artista": False,
    "frasi_bannati": [],
    "ia_simili": False,
    "ia_descrizione": "",
    "dediche": True,
    "classifica_dj": True,
    "punti_dj": {},
    # 1.19 (Spin, 22/11: «aumenterei a 3 canzoni a sera»): chi non è entrato con Google sul sito chiede al massimo
    # questo numero di canzoni a serata; 0 = nessun limite. Dediche e premi solo con l'accesso.
    "canzoni_senza_conto": 3,
    # 1.21 (Spin, 28-29/11): le regole dei livelli del sito (vedi REGOLE_LIVELLI). Spenta, valgono le regole di prima.
    "livelli": True,
    "giro_playlist": True,
    "annunci_attivi": True,
    "annunci": [dict(a) for a in ANNUNCI_PREDEFINITI],
    "annunci_modo": "abbassa",
    "voce_volume": 100,
    "radio_abbassa": "leggero",
    "annunci_voce": "",
    "annunci_sirena": True,
    "aperture_gestionale": True,
    "aperture_entro": "18:15",
    "aperture_apertura": "18:30",
    "premi_dj": True,
    "premi_soglie": {},
    "annuncio_salto": True,
    "annuncio_richieste": True,
    "annuncio_richieste_minuti": 5,
    "voce_stile": "radio",
    "radio_attiva": True,
    "radio_ogni_brani": 4,
    "radio_messaggi": [dict(m) for m in RADIO_PREDEFINITI],
}

# Classifica DJ (1.10): punti a chi usa il jukebox dal telefono. Li conta il jukebox, l'unico che sa chi ha chiesto
# cosa, chi ha votato e cosa è stato bannato. I valori si cambiano dalla gestione (regola punti_dj).
PUNTI_DJ = {
    "richiesta": 10,         # brano messo in coda
    "voto_ricevuto": 5,      # un altro telefono vota il tuo brano (anche chiedendolo quando è già in coda)
    "voto_dato": 1,          # voti il brano di un altro
    "bannato": -15,          # chiedi un brano bannato
    "bannato_ia": -5,        # brano fermato dall'IA per somiglianza ai bannati
    "bannato_da_te": -15,    # il locale banna un tuo brano in coda o mentre suona (e i suoi punti si annullano)
    "dedica_rifiutata": -5,  # dedica fermata dal filtro
}
DJ_VOTI_PER_BRANO = 6        # voti ricevuti che contano per lo stesso brano
DJ_VOTI_STESSO = 3           # voti che contano a serata dallo stesso telefono allo stesso DJ
DJ_VOTI_DATI = 10            # voti dati che contano a serata

# Livelli (1.21, Spin 28-29/11): il livello del profilo del sito decide quanto si usa il jukebox. Soglie di punti SWIG
# uguali al sito (GRADI in src/js/200-punti.js). Per ogni livello: [attesa tra un giro e l'altro in secondi,
# canzoni per giro, voti per giro]. Il giro si apre con la prima canzone o il primo voto; finita l'attesa canzoni e voti
# si ricaricano. Livello 0 = Senza Volto (senza Google): una canzone a sera in tutto, niente voti.
SOGLIE_LIVELLI = (0, 100, 250, 450, 700, 1000, 1400, 1900, 2400, 3000)
NOMI_LIVELLI = ("Senza Volto", "Faccia nuova", "Novizio del cicchetto", "Volto noto", "Uno di casa", "Nottambulo",
                "Mast 'e Fest", "Fuoriclasse", "Signore dei cicchetti", "Leggenda", "Buco Nero")
REGOLE_LIVELLI = ((0, 1, 0), (300, 1, 2), (270, 1, 2), (240, 2, 3), (210, 2, 3), (180, 3, 4), (150, 3, 4),
                  (120, 4, 5), (90, 4, 5), (60, 5, 6), (30, 5, 6))
VOTI_MAX_BRANO = 6           # voti (su e giù) che un brano può ricevere
COLLEZIONE_PUNTI = "SwigPunti"
PUNTI_DAL = time.mktime((2026, 11, 20, 0, 0, 0, 0, 0, -1))   # come maxTot() del sito: tetto ai totali gonfiati
RISULTATI_PAGINA = 10        # risultati per pagina della ricerca («Mostra altri» chiede la pagina dopo)
RISULTATI_MAX = 40
NOME_DJ_MIN, NOME_DJ_MAX = 2, 16
NOMI_RISERVATI = ("swig", "swigbar", "swigshotbar", "theblackhole", "blackhole", "jukebox", "staff", "admin",
                  "gestione", "anonimo", "nessuno")

# Dediche (1.9): una frase corta che il cliente aggiunge alla richiesta e che compare sulle TV mentre il brano suona.
# Il filtro è automatico: regole fisse, elenco di parole (italiano, napoletano, inglese, anche camuffate)
# e, se c'è la chiave dell'API di Anthropic, il giudizio di Claude. Nel dubbio la dedica non va in TV;
# il brano entra in coda lo stesso.
DEDICA_MAX = 60
# radici: bloccano ogni parola che inizia così (dopo aver tolto accenti, numeri al posto di lettere e lettere allungate)
RADICI_VIETATE = (
    "cazz", "minchi", "stronz", "strunz", "vaffancul", "fancul", "affancul", "puttan", "zoccol", "bocchin", "bucchin",
    "pompin", "sborr", "fottut", "fotter", "fottit", "coglion", "merd", "mmerd", "bastard", "ricchion", "culatton",
    "froci", "sfaccimm", "chitemmuort", "chitemuort", "mannaggiat", "porcodi", "porcadi", "diocan", "diopor",
    "porcamadon", "dioboi", "leccacul", "rottinc", "scopat", "scopam", "scopar", "scopiam", "trombat", "succhiam",
    "fuck", "motherf", "shit", "bitch", "cunt", "whore", "slut", "nigg", "faggot", "asshol", "dickhead", "retard",
    "pussy", "wank", "bollock", "twat", "porn", "cocain", "spinell", "hitler", "nazist", "zizz", "culon",
)
# parole intere (troppo corte o troppo comuni per bloccarle come radice: «festa», «Troisi», «nazionale» passano)
PAROLE_VIETATE = (
    "culo", "cul", "troia", "troie", "dick", "cock", "ass", "negro", "negri", "negra", "negre", "zingaro", "zingari",
    "mongolo", "mongola", "handicappato", "cretino", "cretina", "idiota", "idioti", "deficiente", "imbecille",
    "ritardato", "ritardata", "sfigato", "sfigata", "cesso", "chiavare", "chiavata", "tette", "nazi", "duce",
    "canne", "fesso", "fessa", "sesso", "sex",
)
# frasi su più parole (bestemmie, insulti napoletani…), cercate sul testo pulito con le parole separate da spazi
FRASI_VIETATE = (
    r"\b(porco|porca|porko)\s?(dio|madona|madonna|cristo|zio)\b", r"\bdio\s?(cane|porco|boia|bestia|maiale|merda|ladro|serpente|santo)\b",
    r"\bmadon+a\s?(putana|puttana|troia|maiala|zocola|zoccola|ladra)\b", r"\bva\s?fa\s?n?\s?cul", r"\bfan\s?cul",
    r"\bfiglio\s?(di|e|d)\s?(putana|puttana|zocola|zoccola|troia|ndrocchia)", r"\bchi\s?t\s?e\s?muort",
    r"\bmannaggia\s?(a\s?)?(te|chi|morte|dio|cristo)", r"\bvai?\s?a\s?(cagare|morire|mori|fare in cul)",
    r"\bfa\s?schif", r"\bpezzo\s?di\s?(merda|mmerda|cacca)",
)
# parole che contengono una radice vietata ma vanno bene
PAROLE_AMMESSE = ("spinelli", "spinella", "culone")
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b", "@": "a", "$": "s",
                      "€": "e", "!": "i", "|": "i"})


def forma(t):
    """Vocali allungate ridotte a una, consonanti ripetute ridotte a due: «caaazzzzo» diventa «cazzo»."""
    t = re.sub(r"([aeiou])\1+", r"\1", t)
    return re.sub(r"([^aeiou])\1{2,}", r"\1\1", t)


def parole_dedica(testo):
    """Le parole in cui cercare quelle vietate: normali, «ripulite» e lettere staccate riunite («c a z z o»)."""
    base = unicodedata.normalize("NFKD", (testo or "").lower().translate(LEET))
    base = base.encode("ascii", "ignore").decode("ascii")
    parole = re.findall(r"[a-z]+", base)
    # «f*ck», «c*zzo»: l'asterisco al posto di una vocale
    for p in re.findall(r"[a-z]*\*[a-z*]*", base):
        parole += [re.sub(r"\*+", v, p) for v in "aeiou"]
    forme = set(parole) | set(forma(p) for p in parole)
    for gruppo in re.findall(r"(?:\b[a-z]\b[\s.\-_*]*){3,}", base):
        unita = re.sub(r"[^a-z]", "", gruppo)
        forme.add(unita); forme.add(forma(unita))
    return forme, " ".join(forma(p) for p in parole)


def parola_vietata(testo):
    """La prima parola o frase vietata trovata nel testo, o None."""
    forme, frase = parole_dedica(testo)
    parole = set(PAROLE_VIETATE) | set(forma(p) for p in PAROLE_VIETATE)
    for f in forme:
        if f in PAROLE_AMMESSE:
            continue
        if f in parole:
            return f
        for r in RADICI_VIETATE:
            if f.startswith(r) or f.startswith(forma(r)):
                return f
    for r in FRASI_VIETATE:
        m = re.search(r, frase)
        if m:
            return m.group(0)
    return None


def regola_dedica(testo):
    """Controlli fissi: niente link, contatti o numeri di telefono. Restituisce il motivo del rifiuto o None."""
    t = testo.lower()
    if re.search(r"https?:|www\.|\.(com|it|net|org|io|ly|me|eu|info|shop|app)\b|[a-z0-9]\.[a-z]{2,}/", t):
        return "link"
    if re.search(r"[@#]", t) or re.search(r"\S+@\S+", t):
        return "contatti"
    if len(re.sub(r"\D", "", t)) >= 7:
        return "numeri di telefono"
    return None


def pulisci_dedica(testo):
    t = "".join(c for c in (testo or "") if unicodedata.category(c)[0] != "C")
    t = re.sub(r"\s+", " ", t).strip()
    return t[:DEDICA_MAX]

def biquad(x, b0, b1, b2, a1, a2):
    y = [0.0] * len(x)
    x1 = x2 = y1 = y2 = 0.0
    for i, v in enumerate(x):
        o = b0 * v + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, v, y1, o
        y[i] = o
    return y


def filtro(tipo, f, sr, q=0.707, db=0.0):
    """Coefficienti di un filtro biquad (ricette di R. Bristow-Johnson)."""
    w = 2 * math.pi * f / sr
    c, s = math.cos(w), math.sin(w)
    al = s / (2 * q)
    if tipo == "alto":
        b0, b1, b2, a0, a1, a2 = (1 + c) / 2, -(1 + c), (1 + c) / 2, 1 + al, -2 * c, 1 - al
    elif tipo == "basso":
        b0, b1, b2, a0, a1, a2 = (1 - c) / 2, 1 - c, (1 - c) / 2, 1 + al, -2 * c, 1 - al
    else:
        A = 10 ** (db / 40.0)
        b0, b1, b2, a0, a1, a2 = 1 + al * A, -2 * c, 1 - al * A, 1 + al / A, -2 * c, 1 - al / A
    return b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0


def normalizza(x, picco=1.0):
    m = max((abs(v) for v in x), default=0.0)
    return [v * picco / m for v in x] if m > 1e-9 else list(x)


def megafono(x, sr, spinta=3.2):
    """Voce «da megafono»: banda stretta (450-3400 Hz), naso sui 1800 Hz, saturazione ed eco corta di tromba."""
    for tipo, f, q, db in (("alto", 450, 0.707, 0), ("alto", 450, 0.707, 0), ("picco", 1800, 1.0, 9.0),
                           ("basso", 3400, 0.9, 0), ("basso", 3400, 0.9, 0)):
        x = biquad(x, *filtro(tipo, f, sr, q, db))
    x = normalizza(x)
    th = math.tanh(spinta)
    x = [math.tanh(v * spinta) / th for v in x]
    d = int(sr * 0.007)
    x = [v + 0.28 * x[i - d] if i >= d else v for i, v in enumerate(x)]
    return biquad(x, *filtro("basso", 4500, sr))


def suono_sirena(sr, durata=1.25):
    """Sirena che sale e scende (onda tra sinusoide e quadra)."""
    n, fase, out = int(sr * durata), 0.0, []
    for i in range(n):
        p = i / float(n)
        f = 650 + 800 * (p / 0.55) if p < 0.55 else 1450 - 550 * ((p - 0.55) / 0.45)
        fase += 2 * math.pi * f / sr
        s = math.sin(fase)
        tt = i / float(sr)
        inv = min(1.0, tt / 0.05, (durata - tt) / 0.15)
        out.append((0.6 * s + 0.4 * (1.0 if s > 0 else -1.0)) * inv * 0.7)
    return out


def fischio(sr, durata=0.3):
    """Il fischio del megafono che si accende (ritorno del microfono)."""
    n = int(sr * durata)
    return [math.sin(2 * math.pi * 2650 * (i / float(sr)) + 3 * math.sin(2 * math.pi * 7 * i / float(sr)))
            * min(1.0, (i / float(sr)) / 0.2) * 0.35 for i in range(n)]


def gracchio(sr, durata=0.06, seme=7):
    r = random.Random(seme)
    n = int(sr * durata)
    return [r.uniform(-1, 1) * 0.5 * math.exp(-5.0 * i / max(1, n)) for i in range(n)]


def taglia_silenzi(x, soglia=0.01):
    a = next((i for i, v in enumerate(x) if abs(v) > soglia), 0)
    b = next((i for i in range(len(x) - 1, -1, -1) if abs(x[i]) > soglia), len(x) - 1)
    return x[max(0, a - 200):b + 400]


def monta_annuncio(voce, sr, sirena=True):
    """Gracchio, fischio, sirena, voce col megafono, gracchio. Campioni tra -0.9 e 0.9.
    sirena="corta": solo il fischio, per gli annunci veloci (chi salta un brano)."""
    zero = lambda s: [0.0] * int(sr * s)
    pezzi = gracchio(sr)
    if sirena == "corta":
        pezzi += fischio(sr, 0.22) + zero(0.08)
    elif sirena:
        pezzi += fischio(sr) + zero(0.05) + megafono(suono_sirena(sr), sr, 2.0) + zero(0.25)
    else:
        pezzi += zero(0.15)
    pezzi += megafono(taglia_silenzi(voce), sr) + zero(0.12) + gracchio(sr, 0.05, 11)
    return normalizza(pezzi, 0.9)


def leggi_audio(percorso):
    """Campioni (float, primo canale) e frequenza di un WAV o AIFF a 16 bit."""
    if percorso.endswith(".wav"):
        with wave.open(percorso, "rb") as w:
            sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
            raw = w.readframes(w.getnframes())
        grande = False
    else:
        import aifc
        with aifc.open(percorso, "rb") as w:
            sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
            raw = w.readframes(w.getnframes())
        grande = True
    if sw != 2:
        raise ValueError("audio a %d byte" % sw)
    a = array.array("h")
    a.frombytes(raw[:len(raw) // 2 * 2])
    if grande != (sys.byteorder == "big"):
        a.byteswap()
    if ch > 1:
        a = a[::ch]
    return [v / 32768.0 for v in a], sr


def scrivi_audio(percorso, x, sr):
    a = array.array("h", (max(-32767, min(32767, int(v * 32767))) for v in x))
    if sys.byteorder == "big":
        a.byteswap()
    with wave.open(percorso, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(a.tobytes())


def durata_audio(percorso):
    with wave.open(percorso, "rb") as w:
        return w.getnframes() / float(w.getframerate() or 1)


def momento_annuncio(quando, s):
    """Il momento (epoch) di un annuncio della serata s («AAAA-MM-GG»): «20:15», «1:00» (dopo mezzanotte),
    «chiusura» o «chiusura-30». None se il formato è sbagliato."""
    try:
        tm = time.strptime(s, "%Y-%m-%d")
    except ValueError:
        return None
    q = (quando or "").strip().lower().replace(" ", "")
    m = re.fullmatch(r"chiusura(-(\d{1,3}))?", q)
    if m:
        hh, mm = CHIUSURA[tm.tm_wday]
        meno = int(m.group(2) or 0)
    else:
        m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", q)
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
            return None
        hh, mm, meno = int(m.group(1)), int(m.group(2)), 0
    minuti = hh * 60 + mm + (24 * 60 if hh < 6 else 0) - meno
    return time.mktime((tm.tm_year, tm.tm_mon, tm.tm_mday, 0, minuti, 0, 0, 0, -1))


def pulisci_annuncio(testo):
    t = "".join(c for c in (testo or "") if unicodedata.category(c)[0] != "C")
    return re.sub(r"\s+", " ", t).strip()[:ANNUNCIO_MAX]


LIMITI_REGOLE = {
    "canzoni_senza_conto": (0, 20),
    "max_attesa_per_ospite": (1, 10),
    "minuti_tra_richieste": (0, 60),
    "ore_senza_ripetizioni": (0, 24),
    "durata_max_minuti": (2, 30),
    "max_coda": (5, 100),
}

log = logging.getLogger("jukebox")


# --------------------------------------------------------------------------
# Utilita'
# --------------------------------------------------------------------------

def dentro_orario(t=None):
    """1.16: lo SWIG è aperto? Dall'apertura a mezzanotte, poi fino alla chiusura della serata (dal sito)."""
    lt = time.localtime(t or adesso())
    m = lt.tm_hour * 60 + lt.tm_min
    if m >= APRE[0] * 60 + APRE[1]:
        return True
    h, mi = CHIUSURA.get((lt.tm_wday - 1) % 7, (0, 30))
    return m < min(h * 60 + mi, 6 * 60)


def adesso():
    return time.time()


def ora_locale(ts):
    return time.strftime("%H:%M", time.localtime(ts))


def mmss_ms(ms):
    s = int(ms // 1000)
    return "%d:%02d" % (s // 60, s % 60)


def norm(testo):
    """Minuscolo, senza accenti e senza punteggiatura: per confronti e lista nera."""
    testo = unicodedata.normalize("NFKD", testo or "")
    testo = testo.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", " ", testo).strip()


def contiene_parola(testo_norm, voce_norm):
    if not voce_norm:
        return False
    return (" " + voce_norm + " ") in (" " + testo_norm + " ")


def pulisci_nome(nome):
    nome = "".join(c for c in (nome or "") if unicodedata.category(c)[0] != "C")
    nome = re.sub(r"\s+", " ", nome).strip()
    return nome[:18]


def chiave_nome(nome):
    """Il nome DJ per i confronti: «DJ Spin», «dj-spin» e «Dj Spìn» sono lo stesso nome."""
    return norm(nome).replace(" ", "")


def scrivi_json_atomico(percorso, dati):
    tmp = percorso + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dati, f, ensure_ascii=False, indent=1)
    os.replace(tmp, percorso)


def leggi_json(percorso, predefinito):
    try:
        with open(percorso, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return predefinito
    except Exception:
        log.exception("File %s illeggibile: lo metto da parte e riparto", percorso)
        try:
            os.replace(percorso, percorso + ".rotto-%d" % int(adesso()))
        except OSError:
            pass
        return predefinito


def crea_contesto_ssl():
    ctx = ssl.create_default_context()
    # Il Python dei Command Line Tools di macOS a volte non trova i certificati:
    # /etc/ssl/cert.pem è mantenuto da Apple ed è sempre presente.
    if os.path.exists("/etc/ssl/cert.pem"):
        try:
            ctx.load_verify_locations("/etc/ssl/cert.pem")
        except Exception:
            pass
    return ctx


def versione_tupla(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:4])


def versione_del_file(percorso):
    try:
        with open(percorso, encoding="utf-8") as f:
            m = re.search(r'^VERSIONE = "([^"]+)"', f.read(), re.M)
        return m.group(1) if m else None
    except OSError:
        return None


def leggi_json(percorso, predefinito=None):
    try:
        with open(percorso, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return predefinito


def scrivi_json(percorso, dati):
    t = percorso + ".tmp"
    with open(t, "w", encoding="utf-8") as f:
        json.dump(dati, f, ensure_ascii=False)
    os.replace(t, percorso)


def copia_voce(da, a):
    """Copia un file o una cartella del programma, sostituendo quello che c'è."""
    if os.path.isdir(da):
        if os.path.isdir(a):
            shutil.rmtree(a)
        elif os.path.exists(a):
            os.remove(a)
        shutil.copytree(da, a)
    else:
        if os.path.isdir(a):
            shutil.rmtree(a)
        shutil.copy2(da, a)


def unisci_voce(da, a):
    """Installa un file o una cartella del pacchetto: le cartelle si uniscono a quelle che ci sono, file per file.
    Così un aggiornamento può contenere solo i file cambiati (sempre con jukebox.py, che porta la versione)."""
    if os.path.isdir(da):
        if os.path.exists(a) and not os.path.isdir(a):
            os.remove(a)
        os.makedirs(a, exist_ok=True)
        for n in os.listdir(da):
            unisci_voce(os.path.join(da, n), os.path.join(a, n))
    else:
        if os.path.isdir(a):
            shutil.rmtree(a)
        shutil.copy2(da, a)


# Il guardiano lo lancia il jukebox prima di riavviarsi con la versione nuova, fuori dal suo gruppo di processi
# (così launchd non lo ferma insieme al jukebox). Se entro 90 secondi la versione nuova non risponde su /salute,
# rimette i file della versione di prima e la fa ripartire. È un file a parte: non dipende dal codice che cambia.
GUARDIANO = r'''# Guardiano dell'aggiornamento del SWIG Jukebox (lo scrive e lo lancia il jukebox).
import json, os, shutil, signal, sys, time, urllib.request
app, data, porta, attesa, vecchio = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], int(sys.argv[5])
agg = os.path.join(data, "aggiornamento")
ATTESA = float(os.environ.get("SWIG_GUARDIANO_ATTESA") or 90)


def scrivi_log(m):
    print(time.strftime("%d/%m %H:%M:%S"), m, flush=True)


def vivo(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def versione():
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/salute" % porta, timeout=3) as r:
            return json.loads(r.read().decode("utf-8")).get("versione")
    except Exception:
        return None


def esito(dati):
    p = os.path.join(agg, "esito.json")
    with open(p + ".tmp", "w") as f:
        json.dump(dati, f, ensure_ascii=False)
    os.replace(p + ".tmp", p)
    try:
        os.remove(os.path.join(agg, "in_corso.json"))
    except OSError:
        pass


try:
    with open(os.path.join(agg, "in_corso.json")) as f:
        info = json.load(f)
except Exception:
    info = {}
scrivi_log("aspetto la versione %s" % attesa)
for _ in range(60):
    if not vivo(vecchio):
        break
    time.sleep(0.5)
else:
    try:
        os.kill(vecchio, signal.SIGKILL)
    except OSError:
        pass
fine = time.time() + ATTESA
while time.time() < fine:
    if versione() == attesa:
        scrivi_log("versione %s partita" % attesa)
        esito({"ok": True, "da": info.get("da"), "a": attesa, "quando": time.time()})
        sys.exit(0)
    time.sleep(2)
scrivi_log("la versione %s non risponde: rimetto la %s" % (attesa, info.get("da")))
prec = os.path.join(agg, "precedente")
for n in info.get("nuovi") or []:
    p = os.path.join(app, n)
    if os.path.isdir(p):
        shutil.rmtree(p, ignore_errors=True)
    elif os.path.exists(p):
        os.remove(p)
for n in os.listdir(prec):
    if n == "VERSIONE.txt":
        continue
    s, d = os.path.join(prec, n), os.path.join(app, n)
    if os.path.isdir(s):
        shutil.rmtree(d, ignore_errors=True)
        shutil.copytree(s, d)
    else:
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
        shutil.copy2(s, d)
try:
    with open(os.path.join(data, "jukebox.pid")) as f:
        pid = int(f.read().strip())
except Exception:
    pid = None
if pid and pid not in (vecchio, os.getpid()) and vivo(pid):
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
    for _ in range(20):
        if not vivo(pid):
            break
        time.sleep(0.5)
    else:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
prima = info.get("da")
fine = time.time() + ATTESA
while time.time() < fine and versione() != prima:
    time.sleep(2)
esito({"ok": False, "da": prima, "a": attesa, "quando": time.time(), "ripartita": versione(),
       "motivo": "la %s non è partita, è tornata la %s" % (attesa, prima)})
scrivi_log("fatto")
'''


class Errore(Exception):
    def __init__(self, messaggio, codice=400, extra=None):
        Exception.__init__(self, messaggio)
        self.messaggio = messaggio
        self.codice = codice
        self.extra = extra or {}


def mappa_brano(t):
    album = t.get("album") or {}
    immagini = album.get("images") or []

    def vicino(px):
        if not immagini:
            return None
        return sorted(immagini, key=lambda i: abs((i.get("width") or px) - px))[0].get("url")

    return {
        "id": t.get("id"),
        "uri": t.get("uri"),
        "nome": t.get("name") or "",
        "artisti": [a.get("name") or "" for a in (t.get("artists") or [])],
        "album": album.get("name") or "",
        "img": vicino(300),
        "img_piccola": vicino(64),
        "durata": int(t.get("duration_ms") or 0),
        "esplicito": bool(t.get("explicit")),
        "riproducibile": t.get("is_playable", True) is not False,
    }


def titolo_base(nome):
    """Il titolo senza versioni, remix, feat. e simili: "Despacito - Remix (feat. X)" -> "despacito"."""
    n = re.sub(r"\s+-\s+.*$", "", nome or "")
    n = re.sub(r"[\(\[].*?[\)\]]", "", n)
    n = re.sub(r"\s(feat|ft|featuring)\b.*$", "", n, flags=re.I)
    return norm(n)


def chiave_brano(nome, artisti):
    """Nome e primo artista normalizzati, senza "Remastered", "Live" tra parentesi e simili."""
    n = re.sub(r"\s+-\s+.*$", "", nome or "")
    n = re.sub(r"[\(\[].*?[\)\]]", "", n)
    return norm(n) + "|" + norm((artisti or [""])[0])


def chiave_giro(nome, artisti):
    """Codice corto e stabile di un brano per il giro: stesso titolo (senza «Remastered», «Live»…) e stesso artista."""
    return hashlib.sha1(chiave_brano(nome, artisti).encode("utf-8")).hexdigest()[:10]


def serata_di(t=None):
    """La serata a cui appartiene un momento: fino alle 6 del mattino conta la sera prima."""
    return time.strftime("%Y-%m-%d", time.localtime((t or adesso()) - 6 * 3600))


def impronta(gid):
    """Codice anonimo e stabile di un telefono, per contare persone senza salvare il loro codice."""
    return hashlib.sha256(("swig|" + (gid or "")).encode()).hexdigest()[:12]


def motivo_rifiuto(e):
    m = e.messaggio or ""
    if e.extra.get("bannato"):
        return "bannato"
    if m.startswith("Hai già"):
        return "già due in coda"
    if m.startswith("Puoi chiedere il prossimo"):
        return "troppo presto"
    if m.startswith("La coda è piena"):
        return "coda piena"
    if e.codice == 409:
        return "richieste chiuse"
    return m[:48]


def id_playlist(testo):
    """Accetta link (open.spotify.com/playlist/...), uri (spotify:playlist:...) o l'id nudo."""
    testo = (testo or "").strip()
    m = re.search(r"playlist[/:]([A-Za-z0-9]{16,40})", testo) or re.fullmatch(r"([A-Za-z0-9]{16,40})", testo)
    return m.group(1) if m else None


def stesso_brano(a, b):
    if not a or not b:
        return False
    if a.get("uri") and a.get("uri") == b.get("uri"):
        return True
    # Spotify a volte suona un'altra edizione dello stesso brano (uri diverso)
    na, nb = norm(a.get("nome")), norm(b.get("nome"))
    aa = norm((a.get("artisti") or [""])[0])
    ab = norm((b.get("artisti") or [""])[0])
    return bool(na) and na == nb and aa == ab


# --------------------------------------------------------------------------
# Spotify
# --------------------------------------------------------------------------

class Spotify(object):
    def __init__(self, jb):
        self.jb = jb
        self.ctx = crea_contesto_ssl()
        self.fermo_fino = 0.0
        self.lock_token = threading.Lock()

    def _http(self, metodo, url, dati=None, intestazioni=None, timeout=12):
        req = urllib.request.Request(url, data=dati, method=metodo, headers=intestazioni or {})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=self.ctx) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            try:
                corpo = e.read()
            except Exception:
                corpo = b""
            return e.code, corpo, e.headers
        except (urllib.error.URLError, OSError) as e:
            raise Errore("Nessuna connessione con Spotify (%s)" % getattr(e, "reason", e), 503)

    @staticmethod
    def _json(raw):
        try:
            return json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            return None

    # --- token ---------------------------------------------------------

    def _salva_token(self, d):
        with self.jb.lock:
            tok = dict(self.jb.stato.get("token") or {})
            tok["access"] = d["access_token"]
            if d.get("refresh_token"):
                tok["refresh"] = d["refresh_token"]
            tok["scade"] = adesso() + int(d.get("expires_in") or 3600) - 90
            if d.get("scope") is not None:
                tok["scope"] = d["scope"]
            self.jb.stato["token"] = tok
            self.jb.salva()

    def token_da_codice(self, codice, verificatore, redirect_uri):
        corpo = urllib.parse.urlencode({
            "grant_type": "authorization_code",
            "code": codice,
            "redirect_uri": redirect_uri,
            "client_id": self.jb.config["client_id"],
            "code_verifier": verificatore,
        }).encode()
        st, raw, _ = self._http("POST", ACCOUNTS_BASE + "/api/token", corpo,
                                {"Content-Type": "application/x-www-form-urlencoded"})
        d = self._json(raw) or {}
        if st != 200 or "access_token" not in d:
            raise Errore("Spotify ha rifiutato il collegamento: %s" %
                         (d.get("error_description") or d.get("error") or st), 502)
        self._salva_token(d)

    def token(self, forza=False):
        with self.lock_token:
            tok = self.jb.stato.get("token")
            if not tok:
                return None
            if forza or adesso() >= tok.get("scade", 0):
                corpo = urllib.parse.urlencode({
                    "grant_type": "refresh_token",
                    "refresh_token": tok.get("refresh", ""),
                    "client_id": self.jb.config["client_id"],
                }).encode()
                st, raw, _ = self._http("POST", ACCOUNTS_BASE + "/api/token", corpo,
                                        {"Content-Type": "application/x-www-form-urlencoded"})
                d = self._json(raw) or {}
                if st == 200 and "access_token" in d:
                    self._salva_token(d)
                elif st in (400, 401) and d.get("error") in ("invalid_grant", "invalid_client"):
                    log.warning("Spotify ha revocato l'accesso (%s): serve ricollegarlo", d)
                    with self.jb.lock:
                        self.jb.stato["token"] = None
                        self.jb.salva()
                    raise Errore("Spotify si è scollegato: ricollegalo dalla gestione", 503)
                else:
                    raise Errore("Spotify non risponde (rinnovo accesso: %s)" % st, 503)
            return self.jb.stato["token"]["access"]

    # --- chiamate ------------------------------------------------------

    def chiama(self, metodo, percorso, parametri=None, _riprova=True, corpo=None):
        if adesso() < self.fermo_fino:
            raise Errore("Spotify ci ha chiesto di rallentare: riprova tra %d secondi" %
                         int(self.fermo_fino - adesso() + 1), 503)
        tok = self.token()
        if not tok:
            raise Errore("Il jukebox non è collegato a Spotify", 503)
        url = API_BASE + percorso
        if parametri:
            url += "?" + urllib.parse.urlencode(parametri)
        intestazioni = {"Authorization": "Bearer " + tok}
        if corpo is not None:
            dati = json.dumps(corpo).encode("utf-8")
            intestazioni["Content-Type"] = "application/json"
        else:
            dati = b"" if metodo in ("POST", "PUT") else None
        st, raw, h = self._http(metodo, url, dati, intestazioni)
        if st == 401 and _riprova:
            self.token(forza=True)
            return self.chiama(metodo, percorso, parametri, _riprova=False, corpo=corpo)
        if st == 429:
            try:
                attesa = int((h or {}).get("Retry-After") or 10)
            except ValueError:
                attesa = 10
            self.fermo_fino = adesso() + min(max(attesa, 2), 600)
            log.warning("Spotify: troppe richieste, pausa di %ss", attesa)
            raise Errore("Spotify è occupato: riprova tra poco", 503)
        return st, self._json(raw)

    @staticmethod
    def messaggio_errore(st, d, predefinito):
        msg = ""
        if isinstance(d, dict):
            e = d.get("error")
            if isinstance(e, dict):
                msg = e.get("message") or ""
                if e.get("reason") == "PREMIUM_REQUIRED":
                    return "Serve Spotify Premium sull'account collegato"
                if e.get("reason") == "NO_ACTIVE_DEVICE":
                    return "Spotify non sta suonando su nessun dispositivo"
        if st == 404:
            return "Spotify non sta suonando su nessun dispositivo: fai partire la musica"
        if st == 403:
            return "Spotify ha rifiutato il comando (%s)" % (msg or "serve Premium?")
        return "%s (%s %s)" % (predefinito, st, msg)


# --------------------------------------------------------------------------
# Il jukebox
# --------------------------------------------------------------------------

# ==========================================================================
# 1.22 (brief di Spin del 05/12/2026): Chat Live del sito, nella sezione Musica
# --------------------------------------------------------------------------
# Leggere: chiunque, dalle 19:00 alla chiusura vera (si azzera alle 04:00).
# Scrivere: solo chi è entrato con Google. Livelli 0–1 solo con «📍 Sono allo SWIG» (posizione del telefono entro
# 150 m + la sua precisione, vale 6 ore); dal livello 2 (Novizio del cicchetto) anche da casa. Da casa ci sono anche i
# tre messaggi rapidi, con una sola attesa comune di 2 minuti. Massimo 100 caratteri, un messaggio ogni 30 secondi
# (contati qui, per account: due schede non bastano a scavalcarli). Niente link, numeri di telefono, @ e parolacce.
# Eventi automatici (una volta sola): brano messo in coda e nuovo primo della serata a Perfect Pour.
# Staff (verificato con la sua riga di SwigStaffPrivato, leggibile solo da lui): accende e spegne la chat, cancella un
# messaggio, nasconde i messaggi di una persona per la serata (shadowban: lei continua a vederli, gli altri no) e segna
# la posizione del locale dal telefono al banco.
# ==========================================================================
CHAT_MAX = 100
CHAT_PAUSA_S = 30
CHAT_RAPIDI = {"arrivo": "👀 Sto arrivando", "tenetemene": "🥃 Tenetemene uno", "pezzo": "🔥 Grande pezzo"}
CHAT_RAPIDI_PAUSA_S = 120
CHAT_PRESENZA_S = 6 * 3600
CHAT_RAGGIO_M = 150
CHAT_PRECISIONE_MAX_M = 500
CHAT_POSTO = (40.8436, 14.2278)     # Via Scarlatti (a occhio): lo staff lo segna giusto dalla pagina Staff
CHAT_TENUTI = 300
CHAT_MOSTRATI = 80
CHAT_LIV_CASA = 2
CHAT_AZZERA_ORA = 4
COLLEZIONE_STAFF_PRIVATO = "SwigStaffPrivato"
COLLEZIONE_GIOCO = "SwigGioco"


def serata_chat(t=None):
    """La serata della chat: si azzera alle 4 del mattino."""
    return time.strftime("%Y-%m-%d", time.localtime((t or adesso()) - CHAT_AZZERA_ORA * 3600))


def distanza_m(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(min(1, math.sqrt(h)))


def regola_chat(testo):
    """Il motivo per cui un messaggio non va, o None."""
    t = testo.lower()
    if re.search(r"https?:|www\.|\.(com|it|net|org|io|ly|me|eu|info|shop|app|gg|tv|co)\b|[a-z0-9]\.[a-z]{2,}/", t):
        return "Niente link in chat."
    if "@" in t:
        return "Niente @ in chat: qui ci si parla tutti insieme."
    if len(re.sub(r"\D", "", t)) >= 7:
        return "Niente numeri di telefono in chat."
    if parola_vietata(testo):
        return "Questo messaggio non si può mandare: niente parolacce."
    return None


class Chat(object):
    def __init__(self, jb):
        self.jb = jb
        self.serata = None
        self.msg = []
        self.n = 0
        self.ultimo = {}       # account -> momento dell'ultimo messaggio scritto
        self.rapido = {}       # account -> momento dell'ultimo messaggio rapido
        self.presenze = {}     # account -> fino a quando vale «Sono allo SWIG»
        self.ombra = set()     # account nascosti agli altri per la serata
        self.telefono = {}     # telefono -> account (per le letture senza token)
        self.eventi = set()
        self.staff_cache = {}
        self.record = {"letto": 0, "sera": None, "s": None}

    # --- stato --------------------------------------------------------------
    def cfg(self):
        return self.jb.stato.setdefault("chat", {"accesa": True, "posto": None})

    def posto(self):
        p = self.cfg().get("posto")
        return (float(p[0]), float(p[1])) if p else CHAT_POSTO

    def azzera_se_serve(self):
        s = serata_chat()
        if s != self.serata:
            self.serata, self.msg, self.ultimo, self.rapido, self.ombra, self.eventi = s, [], {}, {}, set(), set()
            self.record = {"letto": 0, "sera": None, "s": s}

    def aperta(self):
        """(aperta, motivo): la chat si legge dalle 19:00 alla chiusura vera, se lo staff non l'ha spenta."""
        if not self.cfg().get("accesa", True):
            return False, "La chat è spenta dallo staff."
        if self.jb.fuori_orario_sito or dentro_orario():
            return True, None
        return False, "La chat apre alle %02d:%02d, con lo SWIG." % tuple(APRE)

    def membro_di(self, gid, membro):
        if membro:
            self.telefono[gid] = membro
            if len(self.telefono) > 5000:
                self.telefono.clear()
        return membro or self.telefono.get(gid)

    def nome_di(self, gid, nome):
        d = self.jb.stato["dj"].get(gid) or {}
        if d.get("nome") and not d.get("escluso"):
            return d["nome"]
        nome = pulisci_nome(nome)[:16]
        if len(nome) >= 2 and not self.jb.nome_vietato(nome) and chiave_nome(nome) not in NOMI_RISERVATI:
            return nome
        return "Ospite"

    def presente(self, m):
        return bool(m) and self.presenze.get(m, 0) > adesso()

    # --- lettura ------------------------------------------------------------
    def vista(self, gid, membro=None, dopo=0, staff=False):
        with self.jb.lock:
            self.azzera_se_serve()
            m = self.membro_di(gid, membro)
            ok, motivo = self.aperta()
            ora = adesso()
            lista = []
            if ok or staff:
                for x in self.msg[-CHAT_MOSTRATI:]:
                    if x["id"] <= dopo:
                        continue
                    mio = x["g"] == gid or (m and x["m"] == m)
                    if x.get("ombra") and not mio and not staff:
                        continue
                    v = {k: x[k] for k in ("id", "ora", "tipo", "nome", "liv", "testo") if k in x}
                    v["mio"] = bool(mio)
                    if staff:
                        v["ombra"] = bool(x.get("ombra"))
                    lista.append(v)
            liv = self.jb.liv_noto(gid) if m else 0
            pres = self.presente(m)
            io = {"entrato": bool(m), "livello": liv, "presente": pres,
                  "presente_fino": ora_locale(self.presenze[m]) if pres else None,
                  "da_casa": liv >= CHAT_LIV_CASA, "puo_scrivere": bool(ok and m and (pres or liv >= CHAT_LIV_CASA)),
                  "attesa_s": max(0, int(CHAT_PAUSA_S - (ora - self.ultimo.get(m, 0)))) if m else 0,
                  "rapidi_attesa_s": max(0, int(CHAT_RAPIDI_PAUSA_S - (ora - self.rapido.get(m, 0)))) if m else 0}
            return {"accesa": bool(self.cfg().get("accesa", True)), "aperta": ok, "motivo": motivo, "messaggi": lista,
                    "ultimo_id": self.n, "io": io, "max": CHAT_MAX, "pausa_s": CHAT_PAUSA_S,
                    "rapidi": [{"k": k, "testo": t} for k, t in CHAT_RAPIDI.items()], "liv_casa": CHAT_LIV_CASA,
                    "versione": VERSIONE}

    # --- scrittura ----------------------------------------------------------
    def aggiungi(self, tipo, testo, gid=None, membro=None, nome="", liv=None, ombra=False):
        self.n += 1
        x = {"id": self.n, "t": adesso(), "ora": time.strftime("%H:%M", time.localtime()), "tipo": tipo,
             "nome": nome, "testo": testo, "g": gid, "m": membro}
        if liv is not None:
            x["liv"] = NOMI_LIVELLI[liv]
        if ombra:
            x["ombra"] = True
        self.msg.append(x)
        if len(self.msg) > CHAT_TENUTI:
            del self.msg[:len(self.msg) - CHAT_TENUTI]
        return x

    def controlli(self, gid, membro):
        if not membro:
            raise Errore("Entra con Google dal Profilo per scrivere in chat.", 401)
        ok, motivo = self.aperta()
        if not ok:
            raise Errore(motivo, 403)

    def scrivi(self, gid, membro, testo, nome=""):
        self.controlli(gid, membro)
        liv = self.jb.livello(gid, membro)
        testo = re.sub(r"\s+", " ", "".join(c for c in (testo or "") if unicodedata.category(c)[0] != "C")).strip()
        if not testo:
            raise Errore("Scrivi qualcosa prima di mandare.")
        if len(testo) > CHAT_MAX:
            raise Errore("Massimo %d caratteri." % CHAT_MAX)
        r = regola_chat(testo)
        if r:
            raise Errore(r)
        with self.jb.lock:
            self.azzera_se_serve()
            self.membro_di(gid, membro)
            if liv < CHAT_LIV_CASA and not self.presente(membro):
                raise Errore("Per scrivere tocca «📍 Sono allo SWIG». Da casa puoi scrivere dal livello %s."
                             % NOMI_LIVELLI[CHAT_LIV_CASA], 403, {"serve_presenza": True})
            att = int(CHAT_PAUSA_S - (adesso() - self.ultimo.get(membro, 0)))
            if att > 0:
                raise Errore("Aspetta %d secondi prima del prossimo messaggio." % att, 429, {"attesa_s": att})
            self.ultimo[membro] = adesso()
            self.aggiungi("testo", testo, gid, membro, self.nome_di(gid, nome), liv, membro in self.ombra)
        return self.vista(gid, membro)

    def rapido_invia(self, gid, membro, chiave, nome=""):
        self.controlli(gid, membro)
        if chiave not in CHAT_RAPIDI:
            raise Errore("Messaggio rapido sconosciuto.")
        liv = self.jb.livello(gid, membro)
        with self.jb.lock:
            self.azzera_se_serve()
            self.membro_di(gid, membro)
            att = int(CHAT_RAPIDI_PAUSA_S - (adesso() - self.rapido.get(membro, 0)))
            if att > 0:
                raise Errore("I messaggi rapidi tornano tra %d secondi." % att, 429, {"rapidi_attesa_s": att})
            self.rapido[membro] = adesso()
            self.aggiungi("rapido", CHAT_RAPIDI[chiave], gid, membro, self.nome_di(gid, nome), liv, membro in self.ombra)
        return self.vista(gid, membro)

    def presenza(self, gid, membro, lat, lon, acc):
        if not membro:
            raise Errore("Entra con Google dal Profilo per scrivere in chat.", 401)
        try:
            lat, lon, acc = float(lat), float(lon), max(0.0, float(acc or 0))
        except (TypeError, ValueError):
            raise Errore("Posizione non valida.")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise Errore("Posizione non valida.")
        if acc > CHAT_PRECISIONE_MAX_M:
            raise Errore("La posizione del telefono è troppo vaga (±%d m): riprova tra poco, magari vicino alla porta." % acc, 422)
        d = distanza_m((lat, lon), self.posto())
        if d > CHAT_RAGGIO_M + acc:
            raise Errore("Sembri a circa %d m dallo SWIG. Se sei al banco riprova, o chiedi allo staff." % max(0, d - acc), 403)
        with self.jb.lock:
            self.membro_di(gid, membro)
            self.presenze[membro] = adesso() + CHAT_PRESENZA_S
            for k in [k for k, v in self.presenze.items() if v < adesso()]:
                del self.presenze[k]
        return self.vista(gid, membro)

    # --- eventi automatici ----------------------------------------------------
    def evento_coda(self, gid, brano):
        if not brano:
            return
        with self.jb.lock:
            self.azzera_se_serve()
            if not self.aperta()[0]:
                return
            k = ("coda", gid, brano.get("id") or brano.get("nome"))
            if k in self.eventi:
                return
            self.eventi.add(k)
            d = self.jb.stato["dj"].get(gid) or {}
            chi = d.get("nome") if d.get("nome") and not d.get("escluso") else "Qualcuno"
            art = ", ".join((brano.get("artisti") or [])[:2])
            self.aggiungi("evento", "🎵 %s ha messo in coda «%s»%s" % (chi, brano.get("nome") or "un brano", (" di " + art) if art else ""))

    def controlla_record(self):
        """Ogni minuto, a chat aperta: il primo della serata a Perfect Pour (SwigGioco). La prima lettura non annuncia."""
        with self.jb.lock:
            self.azzera_se_serve()
            if not self.aperta()[0] or adesso() - self.record["letto"] < 60:
                return
            self.record["letto"] = adesso()
            prima = self.record["sera"]
        sera = time.strftime("%Y-%m-%d", time.localtime(adesso() - 6 * 3600))   # la serata del sito finisce alle 6
        corpo = {"dataCollectionId": COLLEZIONE_GIOCO, "query": {"filter": {"membro": True, "serata": sera},
                 "sort": [{"fieldName": "punti", "order": "DESC"}], "paging": {"limit": 1}}}
        try:
            st, d = self.jb.wix_http("/wix-data/v2/items/query", corpo, self.jb.wix_token())
            if st == 401:
                self.jb.wix["token"] = None
                st, d = self.jb.wix_http("/wix-data/v2/items/query", corpo, self.jb.wix_token())
            if st != 200:
                return
            it = ((d or {}).get("dataItems") or [None])[0]
            v = (it or {}).get("data") or {}
            primo = (str(v.get("sigla") or "")[:18], int(v.get("punti") or 0)) if it else None
        except Exception as e:
            log.info("Record di Perfect Pour non letti: %s", e)
            return
        with self.jb.lock:
            self.record["sera"] = primo or prima
            if primo and prima is not None and primo != prima and primo[1] > prima[1] and ("rec",) + primo not in self.eventi:
                self.eventi.add(("rec",) + primo)
                self.aggiungi("evento", "🏆 Nuovo record della serata a Perfect Pour: %s con %d punti" % primo)
            elif primo and prima is None and self.record.get("primo_letto"):
                self.aggiungi("evento", "🏆 Primo record della serata a Perfect Pour: %s con %d punti" % primo)
            self.record["primo_letto"] = True

    def ciclo(self):
        while not self.jb.ferma.wait(20):
            try:
                self.controlla_record()
            except Exception:
                log.exception("Chat: controllo dei record")

    # --- staff --------------------------------------------------------------
    def e_staff(self, token):
        token = str(token or "")
        if len(token) < 20:
            return False
        k = hashlib.sha256(token.encode("utf-8")).hexdigest()
        ora = adesso()
        c = self.staff_cache.get(k)
        if c and c[1] > ora:
            return c[0]
        corpo = {"dataCollectionId": COLLEZIONE_STAFF_PRIVATO, "query": {"paging": {"limit": 1}}}
        try:
            st, d = self.jb.wix_http("/wix-data/v2/items/query", corpo, token)
            si = st == 200 and bool((d or {}).get("dataItems"))
        except Exception as e:
            log.warning("Verifica dello staff non riuscita: %s", e)
            return c[0] if c else False
        self.staff_cache[k] = (si, ora + (600 if si else 120))
        return si

    def staff(self, gid, token, azione, mid=None, lat=None, lon=None):
        if not self.e_staff(token):
            raise Errore("Solo lo staff può farlo.", 403)
        with self.jb.lock:
            self.azzera_se_serve()
            c = self.cfg()
            x = next((y for y in self.msg if str(y["id"]) == str(mid)), None) if mid is not None else None
            if azione == "accendi":
                c["accesa"] = True
            elif azione == "spegni":
                c["accesa"] = False
            elif azione == "cancella" and x:
                self.msg.remove(x)
            elif azione == "ombra" and x and x.get("m"):
                self.ombra.add(x["m"])
                for y in self.msg:
                    if y.get("m") == x["m"]:
                        y["ombra"] = True
            elif azione == "togli_ombra" and x and x.get("m"):
                self.ombra.discard(x["m"])
                for y in self.msg:
                    if y.get("m") == x["m"]:
                        y.pop("ombra", None)
            elif azione == "posto":
                try:
                    c["posto"] = [round(float(lat), 6), round(float(lon), 6)]
                except (TypeError, ValueError):
                    raise Errore("Posizione non valida.")
            elif azione != "vedi":
                raise Errore("Azione sconosciuta o messaggio non trovato.", 404)
            if azione != "vedi":
                self.jb.salva()
        v = self.vista(gid, None, 0, staff=True)
        v["posto"] = list(self.posto())
        v["posto_segnato"] = bool(self.cfg().get("posto"))
        v["ombre"] = len(self.ombra)
        return v


class Jukebox(object):
    def __init__(self):
        self.lock = threading.RLock()
        self.sveglia = threading.Event()
        self.ferma = threading.Event()
        self.sporco = False
        self.config = self.carica_config()
        self.config_mtime = self.mtime_config()
        self.stato = self.carica_stato()
        self.sp = Spotify(self)
        self.player = {"letto": 0, "attivo": False, "suona": False, "brano": None,
                       "progresso": 0, "dispositivo": None, "errore": None}
        self.in_onda = None          # richiesta che sta suonando adesso (se c'è)
        self.ultimo_uri = None
        self.inviato_durante = None  # uri del brano durante il quale abbiamo mandato l'ultima richiesta
        self.cache_ricerche = {}
        self.cache_brani = {}
        self.chat = Chat(self)       # 1.22: Chat Live del sito
        self.conti = {}              # 1.19: impronta del token del sito -> (id dell'iscritto o None, scadenza)
        self.punti_cache = {}        # 1.21: telefono -> (punti SWIG letti dal sito, scadenza)
        self.ricerche_ospite = {}
        self.ricerche_globali = []
        self.tentativi_falliti = []
        self.oauth_in_corso = {}
        self.visti = {}
        self.pl_cache = {}               # id playlist -> {"uri": set, "chiavi": set, "quando": t}
        self.pl_sveglia = threading.Event()
        self.remoto = {"letto": 0, "aggiornato": None, "errore": None, "regole": False}
        self._regole_remote = None
        self.fuori_orario_sito = False
        self.radio_in_attesa = False
        self.volume_da_rimettere = None   # 1.18: volume che Spotify non ha lasciato rimettere (blocco): si rimette appena può
        self._visti_serata = (None, set())
        self.ban_sveglia = threading.Event()
        self.fermo = {"uri": None, "progresso": -1, "da": 0, "azione": 0, "tentativi": 0}
        self.prossimi = []        # i prossimi brani nella coda di Spotify (dalla playlist o messi a mano)
        self.contesto_principale = False   # Spotify sta suonando la playlist principale?
        self.scaletta = []                 # i prossimi brani del giro, già scelti
        self.giro_inviato = None           # il brano del giro mandato a Spotify, finché non parte
        self.giro_tentato = None           # uri del brano durante il quale il giro ha già provato (e non è riuscito)
        self.giro_errore = None
        self._scaletta_per = None
        self.salto_motivo = None           # (uri, motivo, quando): il jukebox stesso ha fatto «avanti» su quel brano
        self.annuncio = None               # annuncio in corso: {"testo", "inizio", "fino"} (per le TV)
        self.annunci_coda = []             # annunci fatti a mano, in attesa
        self.annunci_storia = []           # ultimi annunci (per la gestione)
        self.annunci_sveglia = threading.Event()
        self.genera_lock = threading.Lock()
        self.annuncio_lock = threading.Lock()
        self._voci = None
        self.voci_scarico = {}             # voci da speaker: modello -> {"scarico", "percento", "errore"}
        self.avviato = adesso()
        self.aperture_sveglia = threading.Event()
        self.aperture_errore = None
        self._musica_serata = None
        self.wix = {"token": None, "scade": 0}
        self.salto_premio = None           # ultimo «Salta il brano» di un DJ: {"chi", "brano", "quando"}
        self.voce_in_arrivo = None         # richiesta appena partita, da annunciare
        self.radio_brani = 0               # brani della playlist dall'ultimo intervento della radio
        self.radio_passo = 0
        self.radio_indici = {}
        self.radio_jingle_i = 0
        self.radio_ultimo = None
        self.ultimo_annuncio = 0           # quando è finito l'ultimo annuncio di qualsiasi tipo
        self.ultima_voce_richiesta = 0
        self.prossimi_letti = 0
        self._ultima_frase = None
        cache = self.stato["playlist"].get("bannati_cache") or {}
        self.ban = {k: set(cache.get(k) or []) for k in ("uri", "chiavi", "artisti", "titoli")} if cache else None
        if self.ban is not None:
            self.ban["esempi"] = list(cache.get("esempi") or [])
        self.cache_ia = {}
        self.decisioni_ia = []
        self.errore_ia = None
        self.cache_dediche = {}
        self.dediche = []
        self.agg = {"letto": 0, "disponibile": None, "errore": None, "in_corso": False}
        self.agg_esito = self.esito_aggiornamento()
        # dopo un riavvio, riprendi da dove eri: niente doppioni nei brani passati
        ultimo = (self.stato["passati"] or [None])[-1]
        if ultimo and adesso() - ultimo.get("quando", 0) < 30 * 60:
            self.ultimo_uri = ultimo.get("uri")
            if ultimo.get("richiesta"):
                self.in_onda = {k: ultimo.get(k) for k in ("uri", "nome", "artisti", "chi")}

    # --- file ------------------------------------------------------------

    def carica_config(self):
        cfg = leggi_json(CONFIG_PATH, {})
        cfg.setdefault("client_id", "")
        cfg.setdefault("porta", 8765)
        cfg.setdefault("ascolta", "127.0.0.1")
        cfg.setdefault("indirizzo_pubblico", "")
        if not cfg.get("id_jukebox"):
            cfg["id_jukebox"] = secrets.token_hex(6)
            scrivi_json_atomico(CONFIG_PATH, cfg)
        if not cfg.get("codice_gestione"):
            alfabeto = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
            cfg["codice_gestione"] = "".join(secrets.choice(alfabeto) for _ in range(8))
            scrivi_json_atomico(CONFIG_PATH, cfg)
        return cfg

    def salva_config(self):
        with self.lock:
            scrivi_json_atomico(CONFIG_PATH, self.config)
            self.config_mtime = self.mtime_config()

    @staticmethod
    def mtime_config():
        try:
            return os.path.getmtime(CONFIG_PATH)
        except OSError:
            return 0

    def ricarica_config_se_cambiata(self):
        """Se jukebox.sh ha cambiato config.json (es. indirizzo pubblico), lo rilegge."""
        m = self.mtime_config()
        if m and m != getattr(self, "config_mtime", m):
            nuova = leggi_json(CONFIG_PATH, None)
            if isinstance(nuova, dict):
                with self.lock:
                    for k in ("client_id", "indirizzo_pubblico", "codice_gestione"):
                        if nuova.get(k):
                            self.config[k] = nuova[k]
                log.info("Impostazioni rilette da config.json")
        self.config_mtime = m

    def carica_stato(self):
        st = leggi_json(STATO_PATH, {})
        st.setdefault("token", None)
        regole = dict(REGOLE_PREDEFINITE)
        regole.update(st.get("regole") or {})
        st["regole"] = regole
        # 1.15: «Ultimo giro» un quarto d'ora prima della chiusura (Spin, 21/11/2026). Cambia l'annuncio di partenza
        # solo se è ancora com'era (mezz'ora prima); quelli cambiati a mano dalla gestione restano come sono.
        for a in regole.get("annunci") or []:
            if isinstance(a, dict) and a.get("id") == "ultimo-giro" and a.get("quando") == "chiusura-30":
                a["quando"] = "chiusura-15"
                if a.get("testo") == "Ultimo giro! Mezz'ora alla chiusura: chi deve ordinare, ordini adesso.":
                    a["testo"] = "Ultimo giro! Un quarto d'ora alla chiusura: chi deve ordinare, ordini adesso."
        # 1.16 (Spin, 21/11/2026): la voce degli annunci diventa Sara, una volta sola; dopo si cambia dalla gestione.
        mig = st.setdefault("migrazioni", [])
        if "116-sara" not in mig:
            mig.append("116-sara")
            regole["annunci_voce"] = PREFISSO_NEURALE + "sara"
        st.setdefault("coda", [])
        st.setdefault("passati", [])
        st.setdefault("ospiti", {})
        st.setdefault("sessioni", {})
        st.setdefault("statistiche", {})
        st.setdefault("fedeli", {})
        st.setdefault("dj", {})
        st.setdefault("dj_serata", {"serata": None, "coppie": {}, "dati": {}})
        st.setdefault("dj_nomi_tolti", [])
        st.setdefault("annunci_fatti", {})
        st.setdefault("aperture", {})
        st.setdefault("wix_rt", None)
        g = st.setdefault("giro", {})
        for k, v in (("inizio", 0), ("n", 1), ("suonati", {}), ("saltati", {}), ("interi", {}), ("amati", {}),
                     ("esclusi", []), ("riammessi", []), ("richiesti", {}), ("scelti", 0), ("ultimo", None)):
            g.setdefault(k, v)
        if not g["inizio"]:
            g["inizio"] = adesso() - 86400  # il primo giro comprende i brani passati nelle ultime 24 ore
        if not g["suonati"]:
            # prima volta con il giro: i brani passati nelle ultime 24 ore contano già come suonati
            for p in st.get("passati") or []:
                if p.get("nome"):
                    g["suonati"][chiave_giro(p.get("nome"), p.get("artisti"))] = int(p.get("quando") or 0)
        pl = {"attiva": True, "principale": None, "principale_auto": None, "principale_nome": "",
              "richieste": None, "richieste_nome": "", "da_aggiungere": [], "aggiunti": 0,
              "ultimo": None, "errore": None,
              "bannati": None, "bannati_nome": "", "bannati_n": 0, "bannati_letta": 0, "bannati_errore": None,
              "bannati_cache": None}
        pl.update(st.get("playlist") or {})
        st["playlist"] = pl
        return st

    def salva(self):
        self.sporco = True

    def scrivi_se_serve(self):
        with self.lock:
            if not self.sporco:
                return
            self.sporco = False
            dati = json.loads(json.dumps(self.stato))
        try:
            scrivi_json_atomico(STATO_PATH, dati)
        except Exception:
            log.exception("Non riesco a salvare lo stato")
            self.sporco = True

    def ciclo_salvataggio(self):
        while not self.ferma.wait(2.0):
            self.scrivi_se_serve()
            self.ricarica_config_se_cambiata()
            self.pulizie()

    def pulizie(self):
        with self.lock:
            t = adesso()
            limite = t - 24 * 3600
            self.stato["passati"] = [p for p in self.stato["passati"] if p.get("quando", 0) > limite][-400:]
            if len(self.stato["ospiti"]) > 3000 or int(t) % 600 < 2:
                vecchio = t - 30 * 24 * 3600
                prima = len(self.stato["ospiti"])
                self.stato["ospiti"] = {k: v for k, v in self.stato["ospiti"].items()
                                        if max(v.get("ultima", 0), self.visti.get(k, 0)) > vecchio}
                if len(self.stato["ospiti"]) != prima:
                    self.salva()
            if int(t) % 3600 < 2:
                prima = len(self.stato["dj"])
                self.stato["dj"] = {k: v for k, v in self.stato["dj"].items()
                                    if v.get("ultima", 0) > t - 400 * 86400
                                    and (v.get("nome") or v.get("totale") or v.get("ultima", 0) > t - 30 * 86400)}
                if len(self.stato["dj"]) != prima:
                    self.salva()
            if int(t) % 3600 < 2:
                g = self.stato["giro"]
                vecchio = t - 150 * 86400
                prima = len(g["suonati"])
                g["suonati"] = {k: v for k, v in g["suonati"].items() if v > vecchio}
                if len(g["richiesti"]) > 400:
                    tenuti = sorted(g["richiesti"].items(), key=lambda kv: -kv[1].get("ultima", 0))[:300]
                    g["richiesti"] = dict(tenuti)
                if len(g["suonati"]) != prima:
                    self.salva()
            scadute = [k for k, v in self.stato["sessioni"].items() if v < t]
            for k in scadute:
                del self.stato["sessioni"][k]
                self.salva()
            for k in [k for k, v in self.oauth_in_corso.items() if v["quando"] < t - 900]:
                del self.oauth_in_corso[k]
            for k in [k for k, v in self.cache_ricerche.items() if v[0] < t - 600]:
                del self.cache_ricerche[k]
            if len(self.cache_brani) > 3000:
                self.cache_brani = dict(list(self.cache_brani.items())[-1500:])

    # --- regole e controlli ---------------------------------------------

    @property
    def regole(self):
        return self.stato["regole"]

    def collegato(self):
        return bool(self.stato.get("token"))

    def aperto(self):
        """(True, None) se si accettano richieste, altrimenti (False, motivo)."""
        if not self.config.get("client_id") or not self.collegato():
            return False, "Il jukebox non è ancora collegato a Spotify."
        if not self.regole["richieste_aperte"]:
            return False, "Le richieste sono chiuse in questo momento."
        # 1.16: a locale chiuso niente richieste, anche chiamando il jukebox direttamente (serate speciali: «fuori_orario» dal sito)
        if self.regole.get("solo_in_orario", True) and not self.fuori_orario_sito and not dentro_orario():
            return False, "Lo SWIG è chiuso: le richieste si aprono alle %02d:%02d." % tuple(APRE)
        if self.regole["solo_con_musica"]:
            p = self.player
            if not (p["suona"] and adesso() - p["letto"] < 120):
                return False, "Il jukebox si accende quando parte la musica."
        return True, None

    def in_lista_nera(self, brano):
        voci = [norm(v) for v in self.regole.get("lista_nera") or []]
        testi = [norm(brano.get("nome")), norm(brano.get("album")), norm(" ".join(brano.get("artisti") or []))]
        testi += [norm(a) for a in brano.get("artisti") or []]
        for v in voci:
            for t in testi:
                if contiene_parola(t, v):
                    return True
        return False

    def nome_vietato(self, nome):
        n = norm(nome)
        if parola_vietata(nome) or regola_dedica(nome):
            return True
        return any(contiene_parola(n, norm(v)) for v in self.regole.get("lista_nera") or [])

    def richiesta_uguale(self, brano):
        for r in self.stato["coda"]:
            if stesso_brano(r, brano):
                return r
        return None

    def passato_di_recente(self, brano):
        ore = self.regole["ore_senza_ripetizioni"]
        if ore <= 0:
            return None
        limite = adesso() - ore * 3600
        for p in reversed(self.stato["passati"]):
            if p.get("quando", 0) < limite:
                break
            if stesso_brano(p, brano):
                return p
        return None

    def motivo_blocco(self, brano):
        """None se il brano si può chiedere, altrimenti (tipo, messaggio)."""
        r = self.regole
        if not brano.get("riproducibile", True):
            return ("bloccato", "Non disponibile su Spotify in Italia")
        if r["blocca_espliciti"] and brano.get("esplicito"):
            return ("bloccato", "Stasera niente brani espliciti")
        if brano.get("durata", 0) > r["durata_max_minuti"] * 60000:
            return ("bloccato", "Troppo lungo: massimo %d minuti" % r["durata_max_minuti"])
        if self.in_lista_nera(brano):
            return ("bloccato", "Questo brano non si può chiedere qui")
        if self.player.get("brano") and stesso_brano(self.player["brano"], brano):
            return ("bloccato", "Sta suonando adesso")
        uguale = self.richiesta_uguale(brano)
        if uguale:
            return ("in_coda", uguale["id"])
        p = self.passato_di_recente(brano)
        if p:
            return ("bloccato", "È già passato alle %s" % ora_locale(p["quando"]))
        return None

    def ordina_coda(self):
        t = adesso()
        livelli = self.regole.get("livelli", True)
        # 1.21: in ordine di arrivo; ogni voto sposta il brano di un posto, in su o in giù
        arrivo = {r["id"]: i for i, r in enumerate(sorted((r for r in self.stato["coda"] if r["stato"] == "attesa"),
                                                          key=lambda r: r["creato"]))}

        def chiave(r):
            if r["stato"] == "inviato":
                return (0, r.get("inviato_alle", 0), 0, 0)
            if r.get("in_cima"):
                return (1, r["in_cima"], 0, 0)
            if livelli:
                n = self.netto(r)
                return (2, arrivo.get(r["id"], 0) - n, -n, r["creato"])
            punti = len(r["voti"]) + (t - r["creato"]) / 600.0
            return (2, -punti, r["creato"], 0)

        self.stato["coda"].sort(key=chiave)

    def prossima(self):
        self.ordina_coda()
        for r in self.stato["coda"]:
            if r["stato"] == "attesa":
                return r
        return None

    def inviata(self):
        for r in self.stato["coda"]:
            if r["stato"] == "inviato":
                return r
        return None

    def attesa_ospite(self, gid):
        if self.regole.get("livelli", True):
            liv = self.liv_noto(gid)
            g = self.giro_ospite(gid, liv)
            return self.resto_giro(g, liv) if g["c"] >= REGOLE_LIVELLI[liv][1] else 0
        info = self.stato["ospiti"].get(gid) or {}
        resto = self.regole["minuti_tra_richieste"] * 60 - (adesso() - info.get("ultima", 0))
        return max(0, int(resto))

    # --- 1.21: livelli e giri -------------------------------------------

    @staticmethod
    def netto(r):
        """Voti in su (senza quello di chi l'ha chiesto) meno voti in giù."""
        su = r.get("voti") or []
        return len(su) - (1 if r.get("ospite") in su else 0) - len(r.get("giu") or [])

    @staticmethod
    def ricevuti(r):
        su = r.get("voti") or []
        return len(su) - (1 if r.get("ospite") in su else 0) + len(r.get("giu") or [])

    def punti_sito(self, gid):
        """I punti SWIG di questo telefono, letti dalla classifica del sito (SwigPunti: le righe con ospite = gid,
        scritte dal sito di chi è entrato con Google), con lo stesso tetto del sito. Tenuti 10 minuti.
        Da chiamare senza il lucchetto (va su internet)."""
        ora = adesso()
        with self.lock:
            c = self.punti_cache.get(gid)
        if c and c[1] > ora:
            return c[0]
        tot = None
        try:
            corpo = {"dataCollectionId": COLLEZIONE_PUNTI, "query": {"filter": {"ospite": gid}, "paging": {"limit": 100}}}
            st, d = self.wix_http("/wix-data/v2/items/query", corpo, self.wix_token())
            if st == 401:
                self.wix["token"] = None
                st, d = self.wix_http("/wix-data/v2/items/query", corpo, self.wix_token())
            if st == 200:
                tot = 0
                for x in (d or {}).get("dataItems") or []:
                    v = x.get("data") or {}
                    if v.get("membro") and v.get("ospite") == gid:
                        try:
                            tot = max(tot, int(v.get("totale") or 0))
                        except (TypeError, ValueError):
                            pass
            else:
                log.warning("Punti del sito non letti (%s)", st)
        except Exception as e:
            log.warning("Punti del sito non letti: %s", e)
        if tot is None:
            return c[0] if c else 0
        tetto = (max(0, int((ora - PUNTI_DAL) // 86400)) + 1) * 100 + 140
        tot = max(0, min(tot, tetto))
        with self.lock:
            self.punti_cache[gid] = (tot, ora + 600)
            if len(self.punti_cache) > 3000:
                for k in [k for k, v in self.punti_cache.items() if v[1] < ora]:
                    del self.punti_cache[k]
        return tot

    def livello(self, gid, membro):
        """Livello 0 (Senza Volto) senza Google, altrimenti dai punti del sito. Lo ricorda per le letture (/api/stato).
        Da chiamare senza il lucchetto."""
        liv = 0
        if membro:
            tot = self.punti_sito(gid)
            liv = 1
            for i, soglia in enumerate(SOGLIE_LIVELLI):
                if tot >= soglia:
                    liv = i + 1
        with self.lock:
            self.stato["ospiti"].setdefault(gid, {})["liv"] = [liv, adesso() + 3 * 3600]
        return liv

    def liv_noto(self, gid):
        x = (self.stato["ospiti"].get(gid) or {}).get("liv") or [0, 0]
        return int(x[0]) if x[1] > adesso() else 0

    def giro_ospite(self, gid, liv):
        """Il giro del telefono: si apre con la prima canzone o il primo voto e dura l'attesa del livello.
        Senza Volto il giro è tutta la serata. Va chiamata con il lucchetto."""
        info = self.stato["ospiti"].setdefault(gid, {})
        g = info.get("giro") or {}
        att = REGOLE_LIVELLI[liv][0]
        if g.get("s") != serata_di() or (liv and g.get("t0") and adesso() - g["t0"] >= att):
            g = {"s": serata_di(), "t0": 0, "c": 0, "v": 0}
            info["giro"] = g
        return g

    def resto_giro(self, g, liv):
        if not liv or not g.get("t0"):
            return 0
        return max(0, int(REGOLE_LIVELLI[liv][0] - (adesso() - g["t0"])))

    def io_livello(self, gid):
        liv = self.liv_noto(gid)
        g = self.giro_ospite(gid, liv)
        att, can, vot = REGOLE_LIVELLI[liv]
        return {"n": liv, "nome": NOMI_LIVELLI[liv], "attesa_s": att, "canzoni": can, "voti": vot,
                "canzoni_restano": max(0, can - g["c"]), "voti_restano": max(0, vot - g["v"]),
                "giro_tra_s": self.resto_giro(g, liv) if (g["c"] >= can or g["v"] >= vot) else 0}

    def richieste_ospite(self, gid):
        return [r for r in self.stato["coda"] if r["ospite"] == gid]

    # --- azioni degli ospiti --------------------------------------------

    def limita_ricerche(self, gid):
        t = adesso()
        mie = [x for x in self.ricerche_ospite.get(gid, []) if x > t - 60]
        self.ricerche_globali = [x for x in self.ricerche_globali if x > t - 60]
        if len(mie) >= 12:
            raise Errore("Stai cercando troppo in fretta: aspetta qualche secondo", 429)
        if len(self.ricerche_globali) >= RICERCHE_MINUTO or self.calmo():
            raise Errore("Troppe ricerche in questo momento: riprova tra poco", 429)
        mie.append(t)
        self.ricerche_ospite[gid] = mie
        self.ricerche_globali.append(t)

    def cerca(self, gid, testo, da=0):
        testo = (testo or "").strip()[:80]
        if len(testo) < 2:
            return []
        ok, motivo = self.aperto()
        if not ok:
            raise Errore(motivo, 409)
        # 1.21: «Mostra altri» chiede la pagina dopo (da = 10, 20, 30)
        da = max(0, min(RISULTATI_MAX - RISULTATI_PAGINA, int(da or 0) // RISULTATI_PAGINA * RISULTATI_PAGINA))
        chiave = norm(testo) + ("|%d" % da if da else "")
        with self.lock:
            in_cache = self.cache_ricerche.get(chiave)
        if in_cache and adesso() - in_cache[0] < 600:
            brani = in_cache[1]
        else:
            with self.lock:
                self.limita_ricerche(gid)
            parametri = {"q": testo, "type": "track", "limit": RISULTATI_PAGINA, "market": MERCATO}
            if da:
                parametri["offset"] = da
            st, d = self.sp.chiama("GET", "/search", parametri)
            if st == 403:
                parametri.pop("market", None)
                st, d = self.sp.chiama("GET", "/search", parametri)
            if st != 200 or not isinstance(d, dict):
                raise Errore(Spotify.messaggio_errore(st, d, "Ricerca non riuscita"), 502)
            brani = [mappa_brano(t) for t in ((d.get("tracks") or {}).get("items") or []) if t and t.get("id")]
            with self.lock:
                self.cache_ricerche[chiave] = (adesso(), brani)
                for b in brani:
                    self.cache_brani[b["id"]] = b
        with self.lock:
            risultati = []
            for b in brani:
                x = dict(b)
                blocco = self.motivo_blocco(b)
                if blocco is None:
                    x["stato"] = "ok"
                elif blocco[0] == "in_coda":
                    r = next((r for r in self.stato["coda"] if r["id"] == blocco[1]), None)
                    x["stato"] = "in_coda"
                    x["richiesta"] = blocco[1]
                    x["votato"] = bool(r and gid in r["voti"])
                    x["votato_giu"] = bool(r and gid in (r.get("giu") or []))
                else:
                    x["stato"] = "bloccato"
                    x["motivo"] = blocco[1]
                risultati.append(x)
            return risultati

    def brano_da_id(self, track_id):
        if not re.match(r"^[A-Za-z0-9]{10,40}$", track_id or ""):
            raise Errore("Brano non valido")
        with self.lock:
            b = self.cache_brani.get(track_id)
        if b:
            return b
        st, d = self.sp.chiama("GET", "/tracks/" + track_id, {"market": MERCATO})
        if st == 403:
            st, d = self.sp.chiama("GET", "/tracks/" + track_id)
        if st != 200 or not isinstance(d, dict):
            raise Errore("Brano non trovato su Spotify", 404)
        b = mappa_brano(d)
        with self.lock:
            self.cache_brani[b["id"]] = b
        return b

    def iscritto(self, token):
        """1.19: il sito manda il token di chi è entrato con Google; Wix dice se è un iscritto.
        Risposta tenuta 30 minuti (5 se non è un iscritto). Se Wix non risponde vale l'ultima risposta, se c'è."""
        token = str(token or "")
        if len(token) < 20 or len(token) > 4000:
            return None
        k = hashlib.sha256(token.encode("utf-8")).hexdigest()
        ora = adesso()
        with self.lock:
            c = self.conti.get(k)
        if c and c[1] > ora:
            return c[0]
        try:
            req = urllib.request.Request(WIX_API + "/members/v1/members/my", headers={"Authorization": token, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=6, context=self.sp.ctx) as r:
                d = json.loads(r.read().decode("utf-8") or "{}")
            mid = ((d.get("member") or {}).get("id")) or None
        except urllib.error.HTTPError:
            mid = None
        except Exception as e:
            log.warning("Verifica dell'iscritto non riuscita: %s", e)
            return c[0] if c else None
        with self.lock:
            self.conti[k] = (mid, ora + (1800 if mid else 300))
            if len(self.conti) > 2000:
                for x in [x for x, v in self.conti.items() if v[1] < ora]:
                    del self.conti[x]
        return mid

    def canzoni_sera(self, gid):
        """Canzoni chieste stasera senza l'accesso con Google da questo telefono."""
        c = (self.stato["ospiti"].get(gid) or {}).get("senza_conto") or {}
        return int(c.get("n") or 0) if c.get("s") == serata_di() else 0

    def richiedi(self, gid, track_id, nome, dedica="", membro=None):
        ok, motivo = self.aperto()
        if not ok:
            raise Errore(motivo, 409)
        livelli = self.regole.get("livelli", True)
        liv = self.livello(gid, membro) if livelli else None
        brano = self.brano_da_id(track_id)
        nome = pulisci_nome(nome)
        if nome:
            nome = self.controlla_nome_dj(nome, gid)[0]
        dedica = pulisci_dedica(dedica) if self.regole.get("dediche", True) else ""
        dedica_google = bool(dedica and not membro)
        if dedica_google:
            dedica = ""   # 1.19: le dediche sulle TV solo per chi è entrato con Google
        massimo_sera = int(self.regole.get("canzoni_senza_conto", 3) or 0)
        giudizio = None
        if not self.bannato(brano) and not self.richiesta_uguale(brano):
            giudizio = self.giudizio_ia(brano)
        esito_dedica = None
        if dedica and not self.bannato(brano) and not (giudizio and giudizio[0]) and not self.richiesta_uguale(brano) \
                and not (nome and self.nome_vietato(nome)):
            esito_dedica = self.giudizio_dedica(dedica, nome, brano)
        with self.lock:
            if nome and self.nome_vietato(nome):
                raise Errore("Scegli un altro nome")
            if self.bannato(brano):
                self.evento("bannato", gid, brano)
                log.info("Richiesta bannata: %s - %s", brano.get("nome"), ", ".join(brano.get("artisti") or []))
                if nome:
                    self.registra_nome_dj(gid, nome)
                p = self.dj_punti(gid, self.punti_dj()["bannato"], "brano bannato", brano)
                raise Errore(self.frase_ban(brano), 400, {"bannato": True, "dj_punti": p})
            if giudizio and giudizio[0]:
                self.evento("bannato", gid, brano, motivo="ia")
                if nome:
                    self.registra_nome_dj(gid, nome)
                p = self.dj_punti(gid, self.punti_dj()["bannato_ia"], "bannato per somiglianza", brano)
                raise Errore(self.frase_ban(brano, simile=True), 400, {"bannato": True, "simile": True, "dj_punti": p})
            blocco = self.motivo_blocco(brano)
            if blocco and blocco[0] == "in_coda":
                r = next(r for r in self.stato["coda"] if r["id"] == blocco[1])
                p = 0
                if nome:
                    self.registra_nome_dj(gid, nome)
                if livelli:
                    # 1.21: vale come un voto in su, se ti restano voti in questo giro
                    msg = "Era già in coda"
                    if r["ospite"] != gid and gid not in r["voti"] and gid not in (r.get("giu") or []) and r["stato"] == "attesa":
                        try:
                            p = self.voto_su_giu(gid, r, "su", liv)["dj_punti"]
                            msg = "Era già in coda: ti abbiamo contato il voto"
                        except Errore:
                            pass
                    return {"messaggio": msg, "richiesta": r["id"], "dedica": "non_usata" if dedica else None, "dj_punti": p}
                if gid not in r["voti"]:
                    r["voti"].append(gid)
                    p = self.dj_voto(r, gid, True)
                    self.salva()
                return {"messaggio": "Era già in coda: ti abbiamo contato il voto", "richiesta": r["id"],
                        "dedica": "non_usata" if dedica else None, "dj_punti": p}
            if blocco:
                raise Errore(blocco[1])
            if livelli:
                g = self.giro_ospite(gid, liv)
                canzoni = REGOLE_LIVELLI[liv][1]
                if liv == 0 and g["c"] >= canzoni:
                    raise Errore("Senza Google puoi chiedere una canzone a sera: entra con Google dal Profilo del sito per chiederne altre",
                                 403, {"serve_google": True})
                if g["c"] >= canzoni:
                    resto = self.resto_giro(g, liv)
                    raise Errore("Hai usato %s di questo giro: le prossime tra %d:%02d" % (
                        "la tua canzone" if canzoni == 1 else "le tue %d canzoni" % canzoni, resto // 60, resto % 60),
                        429, {"attendi_s": resto})
                mie = [r for r in self.richieste_ospite(gid) if r["stato"] == "attesa"]
                if len(mie) >= max(1, canzoni):
                    raise Errore("Hai già %d %s in coda: aspetta che %s" % (
                        len(mie), "brano" if len(mie) == 1 else "brani", "passi" if len(mie) == 1 else "passino"))
            else:
                if not membro and massimo_sera and self.canzoni_sera(gid) >= massimo_sera:
                    raise Errore("Senza Google puoi chiedere %d %s a sera: entra con Google dal Profilo del sito per chiederne altre"
                                 % (massimo_sera, "canzone" if massimo_sera == 1 else "canzoni"), 403, {"serve_google": True})
                mie = self.richieste_ospite(gid)
                massimo = self.regole["max_attesa_per_ospite"]
                if len(mie) >= massimo:
                    raise Errore("Hai già %d %s in coda: aspetta che %s" % (
                        len(mie), "brano" if len(mie) == 1 else "brani",
                        "passi" if len(mie) == 1 else "passino"))
                attesa = self.attesa_ospite(gid)
                if attesa > 0:
                    raise Errore("Puoi chiedere il prossimo tra %d:%02d" % (attesa // 60, attesa % 60),
                                 429, {"attendi_s": attesa})
            in_attesa = [r for r in self.stato["coda"] if r["stato"] == "attesa"]
            if len(in_attesa) >= self.regole["max_coda"]:
                raise Errore("La coda è piena: riprova tra qualche brano")
            r = {
                "id": secrets.token_hex(5),
                "creato": adesso(),
                "stato": "attesa",
                "ospite": gid,
                "chi": nome or None,
                "voti": [gid],
                "dedica": dedica if esito_dedica and esito_dedica[0] else None,
            }
            for k in ("uri", "nome", "artisti", "album", "img", "img_piccola", "durata", "esplicito"):
                r[k] = brano.get(k)
            r["track_id"] = brano["id"]
            self.stato["coda"].append(r)
            info = self.stato["ospiti"].setdefault(gid, {})
            info["ultima"] = adesso()
            if livelli:
                g = self.giro_ospite(gid, liv)
                if not g["t0"]:
                    g["t0"] = adesso()
                g["c"] += 1
                r["giro"] = g["t0"]
            if not membro:
                sc = info.get("senza_conto") or {}
                info["senza_conto"] = {"s": serata_di(), "n": (int(sc.get("n") or 0) if sc.get("s") == serata_di() else 0) + 1}
                r["senza_conto"] = True
            if nome:
                info["nome"] = nome
                self.registra_nome_dj(gid, nome)
            r["dj_punti"] = self.dj_punti(gid, self.punti_dj()["richiesta"], "brano in coda", r)
            self.ordina_coda()
            self.salva()
            log.info("Richiesta: %s - %s (%s)", r["nome"], ", ".join(r["artisti"]), nome or "anonimo")
        risposta = {"messaggio": "Aggiunto in coda", "richiesta": r["id"], "dj_punti": r["dj_punti"]}
        if livelli:
            with self.lock:
                risposta["livello"] = self.io_livello(gid)
        if dedica_google:
            risposta["dedica"] = "google"
        if dedica and esito_dedica:
            self.nota_dedica(r["id"], brano, nome, dedica, esito_dedica[0], esito_dedica[1])
            self.evento("dedica" if esito_dedica[0] else "dedica_rifiutata")
            if not esito_dedica[0]:
                with self.lock:
                    meno = self.dj_punti(gid, self.punti_dj()["dedica_rifiutata"], "dedica rifiutata", r)
                    r["dj_punti"] = r.get("dj_punti", 0) + meno
                    risposta["dj_punti"] += meno
            log.info("Dedica %s: «%s» (%s)", "ok" if esito_dedica[0] else "rifiutata", dedica, esito_dedica[1])
            risposta["dedica"] = "ok" if esito_dedica[0] else "rifiutata"
        self.sveglia.set()
        return risposta

    def voto_su_giu(self, gid, r, verso, liv):
        """1.21: un voto in su o in giù, con i voti del giro. Toccare di nuovo lo stesso verso ritira il voto e
        restituisce il gettone, finché il brano non è il primo della coda. Va chiamata con il lucchetto."""
        su, giu = r["voti"], r.setdefault("giu", [])
        gia = "su" if gid in su else "giu" if gid in giu else None
        g = self.giro_ospite(gid, liv)
        p = 0
        if gia:
            if self.prossima() is r:
                raise Errore("È il prossimo brano: il voto non si può più togliere")
            (su if gia == "su" else giu).remove(gid)
            if gia == "su":
                p += self.dj_voto(r, gid, False)
            if g["v"] > 0:
                g["v"] -= 1
            if gia == verso:
                self.ordina_coda()
                self.salva()
                return {"votato": False, "verso": None, "voti": len(su), "netto": self.netto(r), "dj_punti": p}
        if liv == 0:
            raise Errore("Per votare entra con Google dal Profilo del sito", 403, {"serve_google": True})
        voti = REGOLE_LIVELLI[liv][2]
        if g["v"] >= voti:
            resto = self.resto_giro(g, liv)
            raise Errore("Hai finito i voti di questo giro: i prossimi tra %d:%02d" % (resto // 60, resto % 60),
                         429, {"attendi_s": resto})
        if self.ricevuti(r) >= VOTI_MAX_BRANO:
            raise Errore("Questo brano ha già il massimo dei voti")
        (su if verso == "su" else giu).append(gid)
        if not g["t0"]:
            g["t0"] = adesso()
        g["v"] += 1
        if verso == "su":
            p += self.dj_voto(r, gid, True)
        self.ordina_coda()
        self.salva()
        return {"votato": verso == "su", "verso": verso, "voti": len(su), "netto": self.netto(r), "dj_punti": p}

    def vota(self, gid, rid, verso="su", membro=None):
        if self.regole.get("livelli", True):
            verso = "giu" if verso == "giu" else "su"
            liv = self.livello(gid, membro)
            with self.lock:
                r = next((r for r in self.stato["coda"] if r["id"] == rid), None)
                if not r or r["stato"] != "attesa":
                    raise Errore("Questo brano non è più in coda", 404)
                if r["ospite"] == gid:
                    raise Errore("È una tua richiesta: non puoi votarla")
                ris = self.voto_su_giu(gid, r, verso, liv)
                ris["livello"] = self.io_livello(gid)
                return ris
        with self.lock:
            r = next((r for r in self.stato["coda"] if r["id"] == rid), None)
            if not r:
                raise Errore("Questo brano non è più in coda", 404)
            if r["ospite"] == gid:
                raise Errore("È una tua richiesta: il tuo voto c'è già")
            if gid in r["voti"]:
                r["voti"].remove(gid)
                votato = False
            else:
                r["voti"].append(gid)
                votato = True
            p = self.dj_voto(r, gid, votato)
            self.ordina_coda()
            self.salva()
            return {"votato": votato, "voti": len(r["voti"]), "dj_punti": p}

    def ritira(self, gid, rid):
        with self.lock:
            r = next((r for r in self.stato["coda"] if r["id"] == rid), None)
            if not r or r["ospite"] != gid:
                raise Errore("Richiesta non trovata", 404)
            if r["stato"] != "attesa":
                raise Errore("È già partito verso Spotify: non si può più ritirare")
            self.stato["coda"].remove(r)
            self.dj_annulla(r, 0, "brano ritirato")
            # ritirare restituisce il turno: niente attesa per la prossima richiesta
            info = self.stato["ospiti"].get(gid)
            if info and self.regole.get("livelli", True):
                g = info.get("giro") or {}
                if r.get("giro") and g.get("t0") == r["giro"] and g.get("c"):
                    g["c"] -= 1   # 1.21: la canzone torna nel giro
                    if not g["c"] and not g.get("v"):
                        g["t0"] = 0
            elif info:
                info["ultima"] = 0
                sc = info.get("senza_conto") or {}
                if r.get("senza_conto") and sc.get("s") == serata_di() and sc.get("n"):
                    sc["n"] = int(sc["n"]) - 1   # 1.19: una canzone ritirata non conta tra le 3
            self.salva()
            return {"messaggio": "Richiesta ritirata"}

    # --- vista per ospiti e schermo -------------------------------------

    def vista_brano(self, r, gid=None):
        x = {k: r.get(k) for k in ("id", "nome", "artisti", "img", "img_piccola", "durata", "chi", "stato", "dedica")}
        x["voti"] = len(r.get("voti") or [])
        x["giu"] = len(r.get("giu") or [])
        x["netto"] = self.netto(r)
        if gid is not None:
            x["mio"] = r.get("ospite") == gid
            x["votato"] = gid in (r.get("voti") or [])
            x["votato_giu"] = gid in (r.get("giu") or [])
        return x

    def vista_pubblica(self, gid=None):
        with self.lock:
            if gid:
                self.visti[gid] = adesso()
                self.visto(gid)
            ok, motivo = self.aperto()
            p = self.player
            adesso_suona = None
            if p.get("brano"):
                b = p["brano"]
                progresso = p["progresso"]
                if p["suona"]:
                    progresso = min(b["durata"], progresso + int((adesso() - p["letto"]) * 1000))
                adesso_suona = {
                    "nome": b["nome"], "artisti": b["artisti"], "img": b["img"], "album": b.get("album") or "",
                    "durata": b["durata"], "progresso": progresso, "suona": p["suona"],
                    "chi": (self.in_onda or {}).get("chi") if self.in_onda and stesso_brano(self.in_onda, b) else None,
                    "richiesto": bool(self.in_onda and stesso_brano(self.in_onda, b)),
                    "dedica": (self.in_onda or {}).get("dedica") if self.in_onda and stesso_brano(self.in_onda, b) else None,
                }
            self.ordina_coda()
            coda = [self.vista_brano(r, gid) for r in self.stato["coda"][:40]]
            # dopo le richieste, i prossimi brani di Spotify (senza quello in onda e senza le richieste)
            ora_uri = (p.get("brano") or {}).get("uri")
            prossimi = []
            sorgente = self.prossimi
            if self.giro_attivo() and (self.giro_inviato or self.scaletta):
                sorgente = ([self.giro_inviato] if self.giro_inviato else []) + list(self.scaletta)
            for b in sorgente:
                if b["uri"] == ora_uri or any(stesso_brano(r, b) for r in self.stato["coda"]):
                    continue
                prossimi.append({k: b.get(k) for k in ("nome", "artisti", "img", "img_piccola", "durata")})
                if len(prossimi) >= 5:
                    break
            v = {
                "collegato": self.collegato(),
                "aperto": ok,
                "motivo_chiuso": motivo,
                "adesso": adesso_suona,
                "coda": coda,
                "prossimi": prossimi,
                "regole": dict({k: self.regole[k] for k in ("max_attesa_per_ospite", "minuti_tra_richieste",
                                                            "ore_senza_ripetizioni")},
                               dediche=bool(self.regole.get("dediche", True)), dedica_max=DEDICA_MAX,
                               canzoni_senza_conto=int(self.regole.get("canzoni_senza_conto", 3) or 0)),
                "indirizzo": self.config.get("indirizzo_pubblico") or "",
                "ora": int(adesso() * 1000),
                "versione": VERSIONE,
            }
            if gid:
                mie = self.richieste_ospite(gid)
                v["io"] = {
                    "in_coda": len(mie),
                    "attendi_s": self.attesa_ospite(gid),
                    "nome": (self.stato["ospiti"].get(gid) or {}).get("nome") or "",
                    "dj": self.io_dj(gid),
                    "canzoni_sera": self.canzoni_sera(gid),
                }
                if self.regole.get("livelli", True):
                    v["io"]["livello"] = self.io_livello(gid)
            v["livelli"] = bool(self.regole.get("livelli", True))
            v["chat"] = True   # 1.22: il sito mostra la scheda «Chat Live»
            v["classifica_dj"] = bool(self.regole.get("classifica_dj", True))
            sp = self.salto_premio
            if sp and adesso() - sp["quando"] < 40:
                v["salto_premio"] = {"chi": sp["chi"], "brano": sp["brano"], "quando": int(sp["quando"] * 1000)}
            a = self.annuncio
            if a and adesso() < a["fino"]:
                v["annuncio"] = {"testo": a["testo"], "inizio": int(a["inizio"] * 1000), "fino": int(a["fino"] * 1000),
                                 "stile": "megafono" if self.regole.get("voce_stile") == "megafono" else "radio"}
            return v

    # --- gestione --------------------------------------------------------

    def vista_gestione(self):
        v = self.vista_pubblica(None)
        with self.lock:
            v["coda"] = []
            for r in self.stato["coda"]:
                x = self.vista_brano(r)
                x["creato"] = ora_locale(r["creato"])
                x["in_cima"] = bool(r.get("in_cima"))
                v["coda"].append(x)
            v["regole_complete"] = dict(self.regole)
            v["client_id"] = bool(self.config.get("client_id"))
            v["dispositivo"] = self.player.get("dispositivo")
            v["sblocco"] = self.player.get("sblocco")
            v["errore_player"] = self.player.get("errore")
            v["passati"] = [{
                "nome": p.get("nome"), "artisti": p.get("artisti"), "ora": ora_locale(p.get("quando", 0)),
                "chi": p.get("chi"), "richiesta": p.get("richiesta", False),
            } for p in reversed(self.stato["passati"][-50:])]
            v["versione"] = VERSIONE
            v["frasi_predefinite"] = FRASI_BANNATI
            k = self.config.get("chiave_ia") or ""
            v["dediche"] = [dict(x) for x in self.dediche[:30]]
            v["ia"] = {"chiave": bool(k), "chiave_fine": k[-4:] if k else "", "errore": self.errore_ia,
                       "attiva": self.ia_attiva(), "modello": IA_MODELLO,
                       "decisioni": [dict(x) for x in self.decisioni_ia[:15]]}
        v["playlist"] = self.vista_playlist()
        with self.lock:
            v["remoto"] = dict(self.remoto)
            v["remoto"]["letto"] = ora_locale(self.remoto["letto"]) if self.remoto["letto"] else None
        v["statistiche"] = self.statistiche(time.strftime("%Y-%m-%d", time.localtime(adesso() - 8 * 86400)), top=5)
        v["aggiornamento"] = self.vista_aggiornamento()
        v["dj"] = self.vista_dj_gestione()
        v["giro"] = self.vista_giro()
        v["annunci"] = self.vista_annunci()
        v["radio"] = self.vista_radio()
        v["aperture"] = {"errore": self.aperture_errore}  # 1.16: niente sezione Apertura, solo l'eventuale errore d'invio
        v["premi"] = {"attivi": bool(self.regole.get("premi_dj", True)), "voce": bool(self.regole.get("annuncio_salto", True)),
                      "elenco": [dict(p, soglia=s) for p, s in self.soglie_premi()]}
        return v

    def azione(self, nome, rid=None):
        if nome == "siamo_aperti":
            return self.siamo_aperti(str(rid or ""))
        if nome in ("giro_escludi", "giro_riammetti", "giro_ricomincia"):
            return self.azione_giro(nome, str(rid or ""))
        if nome == "salta":
            self.evento("saltato")
            self.salto_motivo = ((self.player.get("brano") or {}).get("uri"), "staff", adesso())
            st, d = self.sp.chiama("POST", "/me/player/next")
            if st not in (200, 202, 204):
                raise Errore(Spotify.messaggio_errore(st, d, "Non riesco a saltare il brano"), 502)
            self.sveglia.set()
            return "Brano saltato"
        if nome in ("apri", "chiudi"):
            with self.lock:
                self.regole["richieste_aperte"] = nome == "apri"
                self.salva()
            return "Richieste aperte" if nome == "apri" else "Richieste chiuse"
        if nome == "banna_adesso":
            with self.lock:
                b = dict(self.player.get("brano") or {})
            if not b:
                raise Errore("Non sta suonando niente")
            self.banna(b)
            with self.lock:
                if self.in_onda and stesso_brano(self.in_onda, b):
                    self.dj_annulla(self.in_onda, self.punti_dj()["bannato_da_te"], "bannato dal locale")
            self.salto_motivo = (b.get("uri"), "banna", adesso())
            self.evento("saltato")
            st, d = self.sp.chiama("POST", "/me/player/next")
            if st not in (200, 202, 204):
                raise Errore("Bannato, ma non riesco a saltarlo: " + Spotify.messaggio_errore(st, d, "salta da Spotify"), 502)
            self.sveglia.set()
            return "«%s» bannato e saltato" % b.get("nome")
        if nome in ("dj_escludi", "dj_riammetti", "dj_togli_nome"):
            return self.azione_dj(nome, str(rid or ""))
        if nome == "perdona_ia":
            return self.perdona_ia(str(rid or ""))
        if nome == "togli_dedica":
            return self.togli_dedica(str(rid or ""))
        if nome == "controlla_aggiornamenti":
            disp = self.controlla_aggiornamenti()
            return "C'è la versione %s" % disp["versione"] if disp else "Hai già l'ultima versione (%s)" % VERSIONE
        if nome == "aggiorna":
            return self.aggiorna_programma()
        if nome == "ripristina":
            return self.ripristina_programma()
        if nome == "svuota":
            with self.lock:
                prima = len(self.stato["coda"])
                self.stato["coda"] = [r for r in self.stato["coda"] if r["stato"] != "attesa"]
                self.salva()
                return "Tolti %d brani dalla coda" % (prima - len(self.stato["coda"]))
        with self.lock:
            r = next((r for r in self.stato["coda"] if r["id"] == rid), None)
        if not r:
            raise Errore("Brano non più in coda", 404)
        if nome == "rimuovi":
            self.evento("tolta")
            with self.lock:
                if r in self.stato["coda"]:
                    self.stato["coda"].remove(r)
                self.dj_annulla(r, 0, "tolto dal locale")
                self.salva()
            if r["stato"] == "inviato":
                return "Tolto dal jukebox, ma era già nella coda di Spotify: toglilo anche da lì"
            return "Tolto dalla coda"
        if nome == "in_cima":
            with self.lock:
                r["in_cima"] = adesso()
                self.ordina_coda()
                self.salva()
            self.sveglia.set()
            return "Passa per primo"
        if nome == "banna":
            tolti = self.banna(r)
            with self.lock:
                self.dj_annulla(r, self.punti_dj()["bannato_da_te"], "bannato dal locale")
            if r["stato"] == "inviato":
                return "Bannato, ma era già nella coda di Spotify: toglilo anche da lì"
            return "«%s» bannato" % r.get("nome")
        if nome == "blocca_artista":
            artista = (r.get("artisti") or [""])[0]
            with self.lock:
                if artista and artista not in self.regole["lista_nera"]:
                    self.regole["lista_nera"].append(artista)
                prima = len(self.stato["coda"])
                self.stato["coda"] = [x for x in self.stato["coda"]
                                      if not (x["stato"] == "attesa" and self.in_lista_nera(x))]
                self.salva()
                tolti = prima - len(self.stato["coda"])
            return "%s bloccato (%d %s dalla coda)" % (artista, tolti, "tolto" if tolti == 1 else "tolti")
        if nome == "suona_ora":
            with self.lock:
                if self.inviata() and self.inviata() is not r:
                    raise Errore("C'è già un brano in arrivo da Spotify: usa 'Passa per primo'")
            if r["stato"] != "inviato":
                self.invia(r)
            self.salto_motivo = ((self.player.get("brano") or {}).get("uri"), "suona_ora", adesso())
            st, d = self.sp.chiama("POST", "/me/player/next")
            if st not in (200, 202, 204):
                raise Errore(Spotify.messaggio_errore(st, d, "Non riesco a farlo partire"), 502)
            self.sveglia.set()
            return "Parte adesso"
        raise Errore("Azione sconosciuta")

    def aggiorna_regole(self, nuove):
        with self.lock:
            r = self.regole
            for k in ("richieste_aperte", "solo_con_musica", "solo_in_orario", "blocca_espliciti", "bannati_artista", "ia_simili", "dediche",
                      "classifica_dj", "giro_playlist", "livelli"):
                if k in nuove:
                    r[k] = bool(nuove[k])
            if "frasi_bannati" in nuove:
                frasi = nuove["frasi_bannati"]
                if isinstance(frasi, str):
                    frasi = frasi.splitlines()
                if not isinstance(frasi, list):
                    raise Errore("Frasi dei bannati non valide")
                pulite = []
                for f in frasi:
                    f = re.sub(r"\s+", " ", str(f)).strip()[:160]
                    if f and f not in pulite:
                        pulite.append(f)
                r["frasi_bannati"] = pulite[:60]
            if "bannati_artista" in nuove:
                self.togli_bannati_dalla_coda()
            for k in ("aperture_gestionale", "premi_dj", "annuncio_salto", "annuncio_richieste", "radio_attiva"):
                if k in nuove:
                    r[k] = bool(nuove[k])
            for k in ("aperture_entro", "aperture_apertura"):
                if k in nuove:
                    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", str(nuove[k] or "").strip())
                    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
                        raise Errore("Orario non valido: scrivi per esempio 18:15")
                    r[k] = "%02d:%02d" % (int(m.group(1)), int(m.group(2)))
            if "voce_stile" in nuove:
                if nuove["voce_stile"] not in ("radio", "megafono"):
                    raise Errore("Stile della voce non valido")
                r["voce_stile"] = nuove["voce_stile"]
            if "voce_volume" in nuove:
                try:
                    r["voce_volume"] = max(20, min(150, int(nuove["voce_volume"])))
                except (TypeError, ValueError):
                    raise Errore("Volume della voce non valido")
            if "radio_abbassa" in nuove:
                if nuove["radio_abbassa"] not in ABBASSA_LIVELLI:
                    raise Errore("Livello non valido")
                r["radio_abbassa"] = nuove["radio_abbassa"]
            if "radio_ogni_brani" in nuove:
                try:
                    r["radio_ogni_brani"] = max(1, min(20, int(nuove["radio_ogni_brani"])))
                except (TypeError, ValueError):
                    raise Errore("Numero di brani non valido")
            if "radio_messaggi" in nuove:
                voci = nuove["radio_messaggi"]
                if not isinstance(voci, list) or len(voci) > 40:
                    raise Errore("Messaggi della radio non validi")
                pulite, ids = [], set()
                for m in voci:
                    if not isinstance(m, dict):
                        raise Errore("Messaggi della radio non validi")
                    testo = pulisci_annuncio(m.get("testo"))
                    if not testo:
                        continue
                    tipo = m.get("tipo") if m.get("tipo") in ("jingle", "promo", "info") else "info"
                    quando = m.get("quando") if m.get("quando") in ("sempre", "happy", "fuori_happy") else "sempre"
                    mid = re.sub(r"[^a-z0-9\-]", "", str(m.get("id") or "").lower())[:24] or secrets.token_hex(4)
                    while mid in ids:
                        mid = secrets.token_hex(4)
                    ids.add(mid)
                    pulite.append({"id": mid, "tipo": tipo, "quando": quando, "testo": testo, "attivo": bool(m.get("attivo", True))})
                r["radio_messaggi"] = pulite
                threading.Thread(target=self.prepara_radio, name="radio", daemon=True).start()
            if "annuncio_richieste_minuti" in nuove:
                try:
                    r["annuncio_richieste_minuti"] = max(0, min(120, int(nuove["annuncio_richieste_minuti"])))
                except (TypeError, ValueError):
                    raise Errore("Minuti non validi")
            if "premi_soglie" in nuove:
                if not isinstance(nuove["premi_soglie"], dict):
                    raise Errore("Soglie dei premi non valide")
                soglie = dict(r.get("premi_soglie") or {})
                for k, v in nuove["premi_soglie"].items():
                    if k not in [p["id"] for p in PREMI_DJ]:
                        continue
                    try:
                        soglie[k] = max(0, min(1000, int(v)))
                    except (TypeError, ValueError):
                        raise Errore("Valore non valido per i premi")
                r["premi_soglie"] = soglie
            if "annunci_attivi" in nuove:
                r["annunci_attivi"] = bool(nuove["annunci_attivi"])
            if "annunci_sirena" in nuove:
                r["annunci_sirena"] = bool(nuove["annunci_sirena"])
            if "annunci_modo" in nuove:
                if nuove["annunci_modo"] not in ("abbassa", "pausa"):
                    raise Errore("Modo degli annunci non valido")
                r["annunci_modo"] = nuove["annunci_modo"]
            if "annunci_voce" in nuove:
                r["annunci_voce"] = re.sub(r"[^\w ()\-.:]", "", str(nuove["annunci_voce"] or ""))[:60]
                threading.Thread(target=self.prepara_radio, name="radio", daemon=True).start()
            if "annunci" in nuove:
                voci = nuove["annunci"]
                if not isinstance(voci, list) or len(voci) > 30:
                    raise Errore("Annunci non validi")
                pulite, ids = [], set()
                for a in voci:
                    if not isinstance(a, dict):
                        raise Errore("Annunci non validi")
                    testo = pulisci_annuncio(a.get("testo"))
                    quando = str(a.get("quando") or "").strip().lower().replace(" ", "")
                    if not testo:
                        continue
                    if momento_annuncio(quando, "2026-11-20") is None:
                        raise Errore("Orario non valido: «%s». Scrivi per esempio 20:15, chiusura o chiusura-30" % quando[:20])
                    giorni = "".join(sorted(set(c for c in str(a.get("giorni") or "1234567") if c in "1234567"))) or "1234567"
                    aid = re.sub(r"[^a-z0-9\-]", "", str(a.get("id") or "").lower())[:24] or secrets.token_hex(4)
                    while aid in ids:
                        aid = secrets.token_hex(4)
                    ids.add(aid)
                    pulite.append({"id": aid, "quando": quando, "giorni": giorni, "testo": testo, "attivo": bool(a.get("attivo", True))})
                r["annunci"] = pulite
            if "giro_playlist" in nuove or "blocca_espliciti" in nuove or "lista_nera" in nuove:
                self.scaletta = []
            if "punti_dj" in nuove:
                if not isinstance(nuove["punti_dj"], dict):
                    raise Errore("Punti DJ non validi")
                punti = dict(r.get("punti_dj") or {})
                for k, v in nuove["punti_dj"].items():
                    if k not in PUNTI_DJ:
                        continue
                    try:
                        punti[k] = max(-100, min(100, int(v)))
                    except (TypeError, ValueError):
                        raise Errore("Valore non valido per i punti DJ")
                r["punti_dj"] = punti
            if "ia_descrizione" in nuove:
                r["ia_descrizione"] = re.sub(r"\s+", " ", str(nuove["ia_descrizione"] or "")).strip()[:600]
            if nuove.get("github_token_cancella"):
                self.config.pop("github_token", None)
                self.salva_config()
                with self.lock:
                    self.agg.update({"letto": 0, "disponibile": None, "errore": None})
            elif str(nuove.get("github_token") or "").strip():
                chiave = str(nuove["github_token"]).strip()
                if not re.match(r"^(github_pat_[A-Za-z0-9_]{20,255}|ghp_[A-Za-z0-9]{30,255})$", chiave):
                    raise Errore("Non sembra una chiave di GitHub: inizia con github_pat_ (o ghp_)")
                self.config["github_token"] = chiave
                self.salva_config()
                with self.lock:
                    self.agg.update({"letto": 0, "errore": None})
            if nuove.get("chiave_ia_cancella"):
                self.config.pop("chiave_ia", None)
                self.salva_config()
            elif str(nuove.get("chiave_ia") or "").strip():
                chiave = str(nuove["chiave_ia"]).strip()
                if not re.match(r"^sk-ant-[A-Za-z0-9_\-]{20,}$", chiave):
                    raise Errore("Non sembra una chiave dell'API di Anthropic: inizia con sk-ant-")
                self.config["chiave_ia"] = chiave
                self.errore_ia = None
                self.salva_config()
            for k, (lo, hi) in LIMITI_REGOLE.items():
                if k in nuove:
                    try:
                        r[k] = max(lo, min(hi, int(nuove[k])))
                    except (TypeError, ValueError):
                        raise Errore("Valore non valido per %s" % k)
            if "lista_nera" in nuove:
                voci = nuove["lista_nera"]
                if isinstance(voci, str):
                    voci = voci.splitlines()
                pulite = []
                for v in voci:
                    v = re.sub(r"\s+", " ", str(v)).strip()[:60]
                    if v and v.lower() not in [x.lower() for x in pulite]:
                        pulite.append(v)
                r["lista_nera"] = pulite[:300]
            if "indirizzo_pubblico" in nuove:
                ind = str(nuove["indirizzo_pubblico"] or "").strip().rstrip("/")
                if ind and not re.match(r"^https?://[^\s/]+(/[^\s]*)?$", ind):
                    raise Errore("L'indirizzo pubblico deve iniziare con https://")
                self.config["indirizzo_pubblico"] = ind
                self.salva_config()
            self.salva()
        return "Regole salvate"

    # --- accesso alla gestione -------------------------------------------

    def entra(self, codice):
        t = adesso()
        with self.lock:
            self.tentativi_falliti = [x for x in self.tentativi_falliti if x > t - 3600]
            n = len(self.tentativi_falliti)
            if n >= 5:
                pausa = min(3600, 30 * (2 ** (n - 5)))
                resto = self.tentativi_falliti[-1] + pausa - t
                if resto > 0:
                    m = int(resto // 60 + 1)
                    raise Errore("Troppi tentativi sbagliati: riprova tra %d %s" % (m, "minuto" if m == 1 else "minuti"), 429)
            pulito = re.sub(r"[^A-Z0-9]", "", (codice or "").upper())
            atteso = re.sub(r"[^A-Z0-9]", "", self.config["codice_gestione"].upper())
            if not pulito or not secrets.compare_digest(pulito, atteso):
                self.tentativi_falliti.append(t)
                log.warning("Codice di gestione sbagliato")
                raise Errore("Codice sbagliato", 403)
            self.tentativi_falliti = []
        return self.nuova_sessione()

    def nuova_sessione(self):
        """Apre una sessione di gestione (60 giorni)."""
        sessione = secrets.token_urlsafe(24)
        with self.lock:
            self.stato["sessioni"][hashlib.sha256(sessione.encode()).hexdigest()] = adesso() + 60 * 24 * 3600
            self.salva()
        return sessione

    def sessione_valida(self, sessione):
        if not sessione:
            return False
        h = hashlib.sha256(sessione.encode()).hexdigest()
        with self.lock:
            return self.stato["sessioni"].get(h, 0) > adesso()

    def esci(self, sessione):
        if sessione:
            with self.lock:
                self.stato["sessioni"].pop(hashlib.sha256(sessione.encode()).hexdigest(), None)
                self.salva()

    # --- collegamento a Spotify (OAuth con PKCE) --------------------------

    def redirect_uri(self):
        return "http://127.0.0.1:%d/callback" % int(self.config["porta"])

    def inizia_oauth(self, dopo="/gestione?collegato=1"):
        if not self.config.get("client_id"):
            raise Errore("Manca il Client ID di Spotify nel file config.json")
        verificatore = secrets.token_urlsafe(64)[:96]
        sfida = base64.urlsafe_b64encode(hashlib.sha256(verificatore.encode()).digest()).decode().rstrip("=")
        stato = secrets.token_urlsafe(16)
        with self.lock:
            self.oauth_in_corso[stato] = {"verificatore": verificatore, "quando": adesso(), "dopo": dopo}
        return ACCOUNTS_BASE + "/authorize?" + urllib.parse.urlencode({
            "client_id": self.config["client_id"],
            "response_type": "code",
            "redirect_uri": self.redirect_uri(),
            "code_challenge_method": "S256",
            "code_challenge": sfida,
            "scope": SCOPES,
            "state": stato,
        })

    def concludi_oauth(self, codice, stato):
        with self.lock:
            dati = self.oauth_in_corso.pop(stato or "", None)
        if not dati:
            raise Errore("Collegamento scaduto: riparti da 'Collega Spotify'")
        self.sp.token_da_codice(codice, dati["verificatore"], self.redirect_uri())
        log.info("Spotify collegato")
        self.sveglia.set()
        return dati.get("dopo") or "/gestione?collegato=1"

    def scollega(self):
        with self.lock:
            self.stato["token"] = None
            self.salva()

    # --- il ciclo che parla con Spotify ----------------------------------

    def invia(self, r):
        st, d = self.sp.chiama("POST", "/me/player/queue", {"uri": r["uri"]})
        if st not in (200, 202, 204):
            msg = Spotify.messaggio_errore(st, d, "Spotify non ha accettato il brano")
            with self.lock:
                self.player["errore"] = msg
            raise Errore(msg, 502)
        with self.lock:
            r["stato"] = "inviato"
            r["inviato_alle"] = adesso()
            self.prossimi_letti = 0
            self.inviato_durante = (self.player.get("brano") or {}).get("uri")
            self.player["errore"] = None
            self.salva()
        log.info("Mandato a Spotify: %s - %s", r["nome"], ", ".join(r["artisti"]))
        if self.regole.get("annuncio_richieste", True):
            threading.Thread(target=self.prepara_voce_richiesta, args=(dict(r),), name="voce", daemon=True).start()

    def aggiorna_prossimi(self):
        """Legge la coda di Spotify (ogni 30 secondi, e subito dopo un cambio di brano o una richiesta
        mandata): serve a far vedere ai clienti le prossime canzoni anche quando non ci sono richieste."""
        t = adesso()
        if t - self.prossimi_letti < 45 or self.calmo():
            return
        self.prossimi_letti = t
        try:
            st, d = self.sp.chiama("GET", "/me/player/queue")
        except Errore:
            return
        if st != 200 or not isinstance(d, dict):
            return
        lista, visti = [], set()
        for x in d.get("queue") or []:
            if not x or x.get("type", "track") != "track" or not x.get("uri") or x["uri"] in visti:
                continue
            visti.add(x["uri"])
            lista.append(mappa_brano(x))
            if len(lista) >= 12:
                break
        with self.lock:
            self.prossimi = lista

    def controlla_inviato_perso(self):
        """L'ultima richiesta mandata non è partita: è ancora nella coda di Spotify?"""
        r = self.inviata()
        if not r:
            return
        if adesso() - r.get("inviato_alle", 0) < 20:
            return
        try:
            st, d = self.sp.chiama("GET", "/me/player/queue")
        except Errore:
            return
        if st != 200 or not isinstance(d, dict):
            return
        in_coda = [mappa_brano(t) for t in (d.get("queue") or []) if t and t.get("type", "track") == "track"]
        if any(stesso_brano(r, b) for b in in_coda):
            return
        with self.lock:
            if r in self.stato["coda"]:
                r["stato"] = "attesa"
                r.pop("inviato_alle", None)
                r["in_cima"] = r.get("in_cima") or 1  # torna subito per primo
                self.salva()
        log.warning("%s non risulta più nella coda di Spotify: lo rimando", r["nome"])

    def cambio_brano(self, brano):
        perso = False
        with self.lock:
            trovata = None
            for r in self.stato["coda"]:
                if stesso_brano(r, brano):
                    trovata = r
                    break
            self.evento("suonato")
            g = self.stato["giro"]
            h = chiave_giro(brano["nome"], brano["artisti"])
            g["suonati"][h] = int(adesso())
            if self.giro_inviato and stesso_brano(self.giro_inviato, brano):
                self.giro_inviato = None
            self.scaletta = [b for b in self.scaletta if not stesso_brano(b, brano)]
            if trovata:
                self.evento("passata")
                self.stato["coda"].remove(trovata)
                self.in_onda = trovata
                self.voce_in_arrivo = dict(trovata)
                voti = max(1, len(trovata.get("voti") or []))
                g["amati"][h] = g["amati"].get(h, 0) + voti
                x = g["richiesti"].setdefault(h, {"nome": brano["nome"], "artisti": brano["artisti"], "uri": brano["uri"],
                                                  "k": chiave_brano(brano["nome"], brano["artisti"]), "n": 0})
                x["n"] += voti
                x["ultima"] = int(adesso())
                pl = self.stato["playlist"]
                if pl.get("attiva") and not self.bannato(brano) and not any(x["uri"] == brano["uri"] for x in pl["da_aggiungere"]):
                    pl["da_aggiungere"].append({"uri": brano["uri"], "nome": brano["nome"], "artisti": brano["artisti"]})
                    pl["da_aggiungere"] = pl["da_aggiungere"][-200:]
                    self.pl_sveglia.set()
            else:
                self.in_onda = None
                perso = self.inviata() is not None
            self.stato["passati"].append({
                "uri": brano["uri"], "nome": brano["nome"], "artisti": brano["artisti"],
                "quando": adesso(), "chi": trovata.get("chi") if trovata else None,
                "richiesta": bool(trovata), "dedica": trovata.get("dedica") if trovata else None,
            })
            self.salva()
        if perso:
            self.controlla_inviato_perso()

    def giro(self):
        """Un controllo: legge cosa suona e, se serve, manda la prossima richiesta.
        Restituisce quanti secondi aspettare prima del prossimo controllo."""
        if not self.collegato() or not self.config.get("client_id"):
            with self.lock:
                self.player.update({"attivo": False, "suona": False, "brano": None, "letto": adesso()})
            return 15
        st, d = self.sp.chiama("GET", "/me/player", {"market": "from_token"})
        t = adesso()
        if st == 204 or not isinstance(d, dict):
            with self.lock:
                self.player.update({"attivo": False, "suona": False, "brano": None, "letto": t,
                                    "dispositivo": None})
            return 20
        if st != 200:
            raise Errore(Spotify.messaggio_errore(st, d, "Lettura del player non riuscita"), 502)
        self.nota_contesto(d.get("context"))
        self.nota_giro_contesto(d.get("context"))
        item = d.get("item")
        brano = mappa_brano(item) if item and d.get("currently_playing_type", "track") == "track" else None
        suona = bool(d.get("is_playing"))
        progresso = int(d.get("progress_ms") or 0)
        disp = d.get("device") or {}
        with self.lock:
            prima = dict(self.player)
            self.player.update({
                "attivo": True, "suona": suona, "brano": brano, "progresso": progresso, "letto": t,
                "dispositivo": disp.get("name"), "tipo_dispositivo": disp.get("type"),
                "volume": disp.get("volume_percent"),
            })
        if brano and brano["uri"] != self.ultimo_uri:
            self.nota_fine_brano(prima, t)
            self.ultimo_uri = brano["uri"]
            self.cambio_brano(brano)
            self.prossimi_letti = 0
            r = self.voce_in_arrivo
            self.voce_in_arrivo = None
            if r and self.regole.get("annuncio_richieste", True):
                threading.Thread(target=self.voce_richiesta, args=(r,), name="voce", daemon=True).start()
            elif not r and suona and self.regole.get("radio_attiva", True):
                self.radio_brani += 1
                if self.radio_tocca():
                    threading.Thread(target=self.voce_radio, name="radio", daemon=True).start()
        if brano and self.giro_attivo() and (not self.scaletta or self._scaletta_per != brano["uri"]):
            with self.lock:
                self._scaletta_per = brano["uri"]
                self.prepara_scaletta()
        if brano and suona:
            self.aggiorna_prossimi()
            if self._musica_serata != serata_di(t):
                self._musica_serata = serata_di(t)
                self.nota_apertura("musica", t)
        if not brano:
            return 8
        attesa = self.controlla_fermo(brano, suona, progresso, t)
        if attesa is not None:
            return attesa
        resto_ms = max(0, brano["durata"] - progresso)
        if suona and resto_ms <= ANTICIPO_S * 1000 and self.inviato_durante != brano["uri"]:
            with self.lock:
                gia = self.inviata()
                r = None if gia else self.prossima()
                dal_giro = not gia and not r and self.giro_tentato != brano["uri"] and self.giro_attivo()
            if r:
                try:
                    self.invia(r)
                except Errore as e:
                    log.warning("Invio non riuscito: %s", e.messaggio)
                    return 5
            elif dal_giro:
                self.giro_tentato = brano["uri"]
                try:
                    self.invia_dal_giro()
                except Errore as e:
                    log.warning("Giro della playlist: %s", e.messaggio)
                    with self.lock:
                        self.giro_errore = e.messaggio
        if not suona:
            return 10
        if resto_ms > (ANTICIPO_S + 3) * 1000:
            return max(1.5, min(8.0, (resto_ms - ANTICIPO_S * 1000) / 1000.0))
        return max(1.5, min(8.0, resto_ms / 1000.0 + 1.0))

    def controlla_fermo(self, brano, suona, progresso, t):
        """Spotify dice che suona ma il brano non va avanti (succede soprattutto nel passaggio
        tra un brano e l'altro): dopo FERMO_S secondi lo sblocca. Restituisce i secondi da
        aspettare se sta tenendo d'occhio un blocco, altrimenti None."""
        f = self.fermo
        if not suona:
            f.update({"uri": None, "progresso": -1, "tentativi": 0})
            return None
        if f["uri"] != brano["uri"] or abs(progresso - f["progresso"]) > 700:
            if f["uri"] != brano["uri"]:
                f["tentativi"] = 0
            f.update({"uri": brano["uri"], "progresso": progresso, "da": t})
            return None
        if t - f["da"] < FERMO_S or t - f["azione"] < FERMO_S:
            return 2.0  # non va avanti: ricontrollo presto
        resto_ms = max(0, brano["durata"] - progresso)
        massimo = 2 if resto_ms > 20000 else 1
        if f["tentativi"] >= massimo:
            # ci ho già provato su questo brano: non insisto (rischierei di saltarne più d'uno)
            with self.lock:
                sb = self.player.get("sblocco") or {}
                if sb.get("ok") is not False or sb.get("brano") != brano["nome"]:
                    log.warning("Spotify resta bloccato su %s: serve chiuderlo e riaprirlo", brano["nome"])
                self.player["sblocco"] = {"ora": ora_locale(t), "brano": brano["nome"], "cosa": "", "ok": False,
                                          "errore": "Spotify resta bloccato: chiudilo e riaprilo sul Mac del locale."}
            f["azione"] = t
            return 8
        f["azione"] = t
        f["tentativi"] += 1
        if resto_ms > 20000 and f["tentativi"] == 1:
            cosa, metodo, percorso = "fatto ripartire", "PUT", "/me/player/play"
        else:
            cosa, metodo, percorso = "passato al brano dopo", "POST", "/me/player/next"
            self.salto_motivo = (brano["uri"], "sblocco", t)
        try:
            st, d = self.sp.chiama(metodo, percorso)
            ok = st in (200, 202, 204)
        except Errore as e:
            st, d, ok = None, {"error": {"message": e.messaggio}}, False
        log.warning("Spotify bloccato su %s a %s dalla fine: %s (%s)", brano["nome"], mmss_ms(resto_ms),
                    cosa if ok else "non ci riesco", st)
        with self.lock:
            self.player["sblocco"] = {"ora": ora_locale(t), "brano": brano["nome"], "cosa": cosa, "ok": ok,
                                      "errore": None if ok else Spotify.messaggio_errore(st, d, "Spotify non risponde")}
        if ok:
            self.evento("sblocco")
        f.update({"progresso": -1, "da": t})
        return 2.5

    # --- playlist delle richieste ------------------------------------------

    def permesso_playlist(self):
        sc = ((self.stato.get("token") or {}).get("scope") or "").split()
        return all(x in sc for x in SCOPI_PLAYLIST)

    def serve_ricollegare(self):
        return self.collegato() and not self.permesso_playlist()

    def nota_contesto(self, ctx):
        """La playlist che sta suonando diventa la playlist principale (se non l'hai scelta a mano)."""
        ctx = ctx or {}
        uri = ctx.get("uri") or ""
        if ctx.get("type") != "playlist" or not uri.startswith("spotify:playlist:"):
            return
        pid = uri.split(":")[-1]
        with self.lock:
            pl = self.stato["playlist"]
            if pid in (pl.get("richieste"), pl.get("principale_auto")):
                return
            pl["principale_auto"] = pid
            if not pl.get("principale"):
                pl["principale_nome"] = ""
            self.salva()
        log.info("Playlist principale (da quella che suona): %s", pid)
        self.pl_sveglia.set()

    def principale(self):
        pl = self.stato["playlist"]
        return pl.get("principale") or pl.get("principale_auto")

    def brani_playlist(self, pid, forza=False):
        c = self.pl_cache.get(pid)
        if c and not forza and adesso() - c["quando"] < 1800:
            return c
        # 1.18: prima chiede solo se la playlist è cambiata (una chiamata); la rilegge tutta solo se è cambiata
        snap = None
        try:
            st, d = self.sp.chiama("GET", "/playlists/%s" % pid, {"fields": "snapshot_id"})
            if st == 200 and isinstance(d, dict):
                snap = d.get("snapshot_id")
        except Errore:
            if c:
                raise
        if c and snap and c.get("snap") == snap:
            c["quando"] = adesso()
            return c
        uri, chiavi, artisti, titoli, esempi, offset, lista = set(), set(), set(), set(), [], 0, []
        while offset < 10000:
            if offset:
                time.sleep(1.0)  # 1.18: a rate, un pezzo al secondo, non tutto di fila
            st, d = self.sp.chiama("GET", "/playlists/%s/items" % pid, {"limit": 50, "offset": offset})
            if st != 200 or not isinstance(d, dict):
                raise Errore(Spotify.messaggio_errore(st, d, "Non riesco a leggere una playlist"), 404 if st == 404 else 502)
            voci = d.get("items") or []
            for v in voci:
                t = (v or {}).get("item") or (v or {}).get("track")
                if not t or t.get("type", "track") != "track" or not t.get("uri"):
                    continue
                nomi = [a.get("name") for a in (t.get("artists") or [])]
                uri.add(t["uri"])
                chiavi.add(chiave_brano(t.get("name"), nomi))
                if nomi and norm(nomi[0]):
                    artisti.add(norm(nomi[0]))
                if titolo_base(t.get("name")):
                    titoli.add(titolo_base(t.get("name")))
                if len(esempi) < 120:
                    esempi.append("%s — %s" % (t.get("name") or "", ", ".join(n for n in nomi if n)))
                if t.get("is_local"):
                    continue
                b = mappa_brano(t)
                b["h"] = chiave_giro(b["nome"], b["artisti"])
                b["an"] = norm((b["artisti"] or [""])[0])
                b["k"] = chiave_brano(b["nome"], b["artisti"])
                b.pop("album", None)
                lista.append(b)
            offset += len(voci)
            if not voci or not d.get("next"):
                break
        c = {"uri": uri, "chiavi": chiavi, "artisti": artisti, "titoli": titoli, "esempi": esempi, "quando": adesso(),
             "lista": lista, "snap": snap}
        self.pl_cache[pid] = c
        return c

    def nome_playlist(self, pid):
        try:
            st, d = self.sp.chiama("GET", "/playlists/" + pid, {"fields": "name"})
        except Errore:
            return ""
        return (d.get("name") or "") if st == 200 and isinstance(d, dict) else ""

    def trova_o_crea_playlist(self, nome, descrizione):
        """Cerca tra le playlist dell'account quella con questo nome; se non c'è, la crea (privata)."""
        pid = None
        offset = 0
        while offset < 1000 and not pid:  # c'è già? (per esempio dopo una reinstallazione o su un altro Mac)
            st, d = self.sp.chiama("GET", "/me/playlists", {"limit": 50, "offset": offset})
            if st != 200 or not isinstance(d, dict):
                break
            voci = d.get("items") or []
            pid = next((p["id"] for p in voci if p and p.get("name") == nome and p.get("id")), None)
            offset += len(voci)
            if not voci or not d.get("next"):
                break
        if not pid:
            st, d = self.sp.chiama("POST", "/me/playlists", corpo={
                "name": nome, "public": False, "description": descrizione})
            if st not in (200, 201) or not isinstance(d, dict) or not d.get("id"):
                raise Errore(Spotify.messaggio_errore(st, d, "Spotify non mi lascia creare la playlist") +
                             ". Creala tu in Spotify e incolla il link nella gestione.", 502)
            pid = d["id"]
            log.info("Creata la playlist «%s»: %s", nome, pid)
        return pid

    def playlist_richieste(self):
        pl = self.stato["playlist"]
        if pl.get("richieste"):
            return pl["richieste"]
        pid = self.trova_o_crea_playlist(NOME_PLAYLIST_RICHIESTE, DESCRIZIONE_PLAYLIST_RICHIESTE)
        with self.lock:
            pl["richieste"] = pid
            pl["richieste_nome"] = NOME_PLAYLIST_RICHIESTE
            self.salva()
        return pid

    def lavora_playlist(self):
        """Aggiunge alla playlist delle richieste i brani chiesti che non sono nella principale.
        Restituisce quanti secondi aspettare."""
        pl = self.stato["playlist"]
        self.rinfresca_giro()
        with self.lock:
            if not pl.get("attiva") or not pl["da_aggiungere"]:
                pl["errore"] = None
                return 120
        if not self.collegato():
            return 30
        if not self.permesso_playlist():
            raise Errore("Per la playlist delle richieste ricollega Spotify dal Mac del jukebox: serve un permesso in più.")
        pid = self.principale()
        if not pid:
            raise Errore("Aspetto di sapere qual è la playlist principale: fai suonare la playlist dello SWIG.")
        principale = self.brani_playlist(pid)
        if not pl.get("principale_nome"):
            nome = self.nome_playlist(pid)
            with self.lock:
                pl["principale_nome"] = nome
        rid = self.playlist_richieste()
        try:
            richieste = self.brani_playlist(rid)
        except Errore as e:
            if e.codice == 404:
                with self.lock:
                    pl["richieste"] = None
                    self.salva()
            raise
        for _ in range(10):
            with self.lock:
                if not pl["da_aggiungere"]:
                    break
                b = pl["da_aggiungere"][0]
            k = chiave_brano(b["nome"], b["artisti"])
            if b["uri"] in principale["uri"] or k in principale["chiavi"]:
                log.info("Già nella playlist principale: %s", b["nome"])
            elif b["uri"] in richieste["uri"] or k in richieste["chiavi"]:
                pass
            else:
                st, d = self.sp.chiama("POST", "/playlists/%s/items" % rid, corpo={"uris": [b["uri"]]})
                if st == 404:
                    with self.lock:
                        pl["richieste"] = None
                        self.salva()
                    raise Errore("La playlist delle richieste non c'è più: ne creo una nuova")
                if st not in (200, 201):
                    raise Errore(Spotify.messaggio_errore(st, d, "Spotify non ha aggiunto il brano alla playlist"), 502)
                richieste["uri"].add(b["uri"])
                richieste["chiavi"].add(k)
                with self.lock:
                    pl["aggiunti"] = int(pl.get("aggiunti") or 0) + 1
                    pl["ultimo"] = {"nome": b["nome"], "artisti": b["artisti"], "quando": adesso()}
                log.info("Aggiunto alla playlist delle richieste: %s", b["nome"])
            with self.lock:
                if pl["da_aggiungere"] and pl["da_aggiungere"][0] is b:
                    pl["da_aggiungere"].pop(0)
                pl["errore"] = None
                self.salva()
        return 3 if pl["da_aggiungere"] else 120

    def ciclo_playlist(self):
        while not self.ferma.is_set():
            try:
                attesa = self.lavora_playlist()
            except Errore as e:
                with self.lock:
                    if self.stato["playlist"].get("errore") != e.messaggio:
                        log.warning("Playlist delle richieste: %s", e.messaggio)
                    self.stato["playlist"]["errore"] = e.messaggio
                    self.salva()
                attesa = max(60, self.sp.fermo_fino - adesso())
            except Exception:
                log.exception("Errore nella playlist delle richieste")
                attesa = 120
            self.pl_sveglia.wait(attesa)
            self.pl_sveglia.clear()

    def imposta_playlist(self, d):
        with self.lock:
            pl = self.stato["playlist"]
            msg = "Fatto"
            if "attiva" in d:
                pl["attiva"] = bool(d["attiva"])
                msg = "Playlist delle richieste accesa" if pl["attiva"] else "Playlist delle richieste spenta"
            if "principale" in d:
                testo = str(d.get("principale") or "").strip()
                if not testo:
                    pl["principale"] = None
                    msg = "Playlist principale: uso quella che suona"
                else:
                    pid = id_playlist(testo)
                    if not pid:
                        raise Errore("Non sembra il link di una playlist di Spotify")
                    pl["principale"] = pid
                    msg = "Playlist principale impostata"
                pl["principale_nome"] = ""
            if "richieste" in d:
                testo = str(d.get("richieste") or "").strip()
                pid = id_playlist(testo) if testo else None
                if testo and not pid:
                    raise Errore("Non sembra il link di una playlist di Spotify")
                pl["richieste"] = pid
                pl["richieste_nome"] = ""
                msg = "Playlist delle richieste impostata" if pid else "Creo io la playlist delle richieste"
            if "bannati" in d:
                testo = str(d.get("bannati") or "").strip()
                pid = id_playlist(testo) if testo else None
                if testo and not pid:
                    raise Errore("Non sembra il link di una playlist di Spotify")
                pl["bannati"] = pid
                pl["bannati_nome"] = ""
                msg = "Playlist dei bannati impostata" if pid else "Uso la playlist «%s»" % NOME_PLAYLIST_BANNATI
                self.ban_sveglia.set()
            if d.get("rileggi_bannati"):
                msg = "Rileggo la playlist dei bannati"
                self.ban_sveglia.set()
            pl["errore"] = None
            self.salva()
        self.pl_sveglia.set()
        return msg

    def vista_playlist(self):
        with self.lock:
            pl = self.stato["playlist"]
            pid, rid = self.principale(), pl.get("richieste")
            u = pl.get("ultimo")
            return {
                "attiva": bool(pl.get("attiva")),
                "principale": {"id": pid, "nome": pl.get("principale_nome") or "", "a_mano": bool(pl.get("principale")),
                               "link": "https://open.spotify.com/playlist/" + pid if pid else None},
                "richieste": {"id": rid, "nome": pl.get("richieste_nome") or NOME_PLAYLIST_RICHIESTE,
                              "link": "https://open.spotify.com/playlist/" + rid if rid else None},
                "in_attesa": len(pl["da_aggiungere"]),
                "aggiunti": int(pl.get("aggiunti") or 0),
                "ultimo": {"nome": u["nome"], "artisti": u["artisti"], "ora": ora_locale(u["quando"])} if u else None,
                "errore": pl.get("errore"),
                "ricollega": self.serve_ricollegare(),
                "bannati": {"id": pl.get("bannati"), "nome": pl.get("bannati_nome") or NOME_PLAYLIST_BANNATI,
                            "link": "https://open.spotify.com/playlist/" + pl["bannati"] if pl.get("bannati") else None,
                            "n": int(pl.get("bannati_n") or 0), "errore": pl.get("bannati_errore"),
                            "letta": ora_locale(pl["bannati_letta"]) if pl.get("bannati_letta") else None},
            }

    # --- playlist dei bannati ----------------------------------------------

    def playlist_bannati(self):
        pl = self.stato["playlist"]
        if pl.get("bannati"):
            return pl["bannati"]
        pid = self.trova_o_crea_playlist(NOME_PLAYLIST_BANNATI, DESCRIZIONE_PLAYLIST_BANNATI)
        with self.lock:
            pl["bannati"] = pid
            pl["bannati_nome"] = NOME_PLAYLIST_BANNATI
            self.salva()
        return pid

    def bannato(self, brano):
        """True se il brano è nella playlist dei bannati (anche in un'altra edizione),
        o se è di un artista bannato quando è accesa la regola sugli artisti."""
        b = self.ban
        if not b or not brano:
            return False
        if brano.get("uri") in b["uri"] or chiave_brano(brano.get("nome"), brano.get("artisti")) in b["chiavi"]:
            return True
        # tutte le versioni dello stesso brano, anche cantate da altri: stesso titolo (per i titoli di
        # almeno 5 lettere) o titolo che lo contiene, tipo "Trapanarella 2.0" (per i titoli di almeno 9)
        base, completo = titolo_base(brano.get("nome")), norm(brano.get("nome"))
        for t in b.get("titoli") or ():
            lettere = len(t.replace(" ", ""))
            if lettere >= 5 and base == t:
                return True
            if lettere >= 9 and contiene_parola(completo, t):
                return True
        if self.regole.get("bannati_artista"):
            return any(norm(a) in b["artisti"] for a in (brano.get("artisti") or []) if norm(a))
        return False

    def frase_ban(self, brano, simile=False):
        frasi = [f for f in (self.regole.get("frasi_bannati") or []) if f.strip()] or (FRASI_SIMILI if simile else FRASI_BANNATI)
        scelte = [f for f in frasi if f != self._ultima_frase] or frasi
        f = secrets.choice(scelte)
        self._ultima_frase = f
        nome = re.sub(r"\s+-\s+.*$", "", brano.get("nome") or "").strip() or "Questo brano"
        artista = (brano.get("artisti") or [""])[0] or "Questo artista"
        return f.replace("{brano}", nome).replace("{artista}", artista)

    def salva_cache_ban(self):
        pl = self.stato["playlist"]
        b = self.ban or {"uri": set(), "chiavi": set(), "artisti": set(), "titoli": set(), "esempi": []}
        pl["bannati_cache"] = {k: sorted(b.get(k) or ())[:5000] for k in ("uri", "chiavi", "artisti", "titoli")}
        pl["bannati_cache"]["esempi"] = list(b.get("esempi") or [])[:120]
        pl["bannati_n"] = len(b["uri"])

    def aggiungi_a_ban(self, brano):
        if self.ban is None:
            self.ban = {"uri": set(), "chiavi": set(), "artisti": set(), "titoli": set(), "esempi": []}
        self.ban["uri"].add(brano["uri"])
        self.ban["chiavi"].add(chiave_brano(brano.get("nome"), brano.get("artisti")))
        if titolo_base(brano.get("nome")):
            self.ban.setdefault("titoli", set()).add(titolo_base(brano.get("nome")))
        self.ban.setdefault("esempi", []).append("%s — %s" % (brano.get("nome") or "", ", ".join(brano.get("artisti") or [])))
        primo = norm((brano.get("artisti") or [""])[0])
        if primo:
            self.ban["artisti"].add(primo)
        self.salva_cache_ban()

    def togli_bannati_dalla_coda(self):
        """Toglie dalla coda (solo i brani non ancora mandati a Spotify) e dalla playlist delle
        richieste in arrivo i brani bannati. Restituisce quanti ne ha tolti dalla coda."""
        prima = len(self.stato["coda"])
        for r in self.stato["coda"]:
            if r["stato"] == "attesa" and self.bannato(r):
                self.dj_annulla(r, self.punti_dj()["bannato_da_te"], "bannato dal locale")
        self.stato["coda"] = [r for r in self.stato["coda"] if not (r["stato"] == "attesa" and self.bannato(r))]
        pl = self.stato["playlist"]
        pl["da_aggiungere"] = [x for x in pl["da_aggiungere"] if not self.bannato(x)]
        tolti = prima - len(self.stato["coda"])
        if tolti:
            log.info("Tolti dalla coda %d brani bannati", tolti)
            self.salva()
        return tolti

    def leggi_bannati(self):
        """Rilegge la playlist dei bannati. Restituisce quanti secondi aspettare prima di rileggerla."""
        if self.calmo():
            return 120
        if not self.collegato():
            return 30
        if not self.permesso_playlist():
            raise Errore("Per la playlist dei bannati ricollega Spotify dal Mac del jukebox: serve un permesso in più.")
        pid = self.playlist_bannati()
        try:
            c = self.brani_playlist(pid, forza=True)
        except Errore as e:
            if e.codice == 404:
                with self.lock:
                    self.stato["playlist"]["bannati"] = None
                    self.salva()
            raise
        nome = None
        if not self.stato["playlist"].get("bannati_nome"):
            nome = self.nome_playlist(pid)
        with self.lock:
            pl = self.stato["playlist"]
            if pl.get("bannati") != pid:  # cambiata nel frattempo dalla gestione
                return 1
            if nome:
                pl["bannati_nome"] = nome
            prima = self.ban
            self.ban = {k: set(c[k]) for k in ("uri", "chiavi", "artisti", "titoli")}
            self.ban["esempi"] = list(c["esempi"])
            if not prima or prima["uri"] != self.ban["uri"]:
                log.info("Playlist dei bannati: %d brani", len(self.ban["uri"]))
            self.salva_cache_ban()
            pl["bannati_letta"] = adesso()
            pl["bannati_errore"] = None
            self.togli_bannati_dalla_coda()
            self.salva()
        return 90

    def ciclo_bannati(self):
        while not self.ferma.is_set():
            try:
                attesa = self.leggi_bannati()
            except Errore as e:
                with self.lock:
                    if self.stato["playlist"].get("bannati_errore") != e.messaggio:
                        log.warning("Playlist dei bannati: %s", e.messaggio)
                    self.stato["playlist"]["bannati_errore"] = e.messaggio
                    self.salva()
                attesa = max(60, self.sp.fermo_fino - adesso())
            except Exception:
                log.exception("Errore nella playlist dei bannati")
                attesa = 120
            self.ban_sveglia.wait(attesa)
            self.ban_sveglia.clear()

    # --- brani simili ai bannati (intelligenza artificiale) ---------------------

    def ia_attiva(self):
        b = self.ban or {}
        return bool(self.regole.get("ia_simili") and self.config.get("chiave_ia")
                    and (b.get("esempi") or (self.regole.get("ia_descrizione") or "").strip()))

    def nella_principale(self, brano):
        pid = self.principale()
        c = self.pl_cache.get(pid) if pid else None
        return bool(c and (brano.get("uri") in c["uri"] or chiave_brano(brano.get("nome"), brano.get("artisti")) in c["chiavi"]))

    def chiama_ia(self, sistema, testo):
        corpo = json.dumps({"model": IA_MODELLO, "max_tokens": 120, "system": sistema,
                            "messages": [{"role": "user", "content": testo}]}).encode("utf-8")
        req = urllib.request.Request(IA_BASE + "/v1/messages", data=corpo, method="POST", headers={
            "x-api-key": self.config.get("chiave_ia") or "", "anthropic-version": "2023-06-01",
            "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=7, context=self.sp.ctx) as r:
                d = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                msg = (json.loads(e.read().decode("utf-8")).get("error") or {}).get("message") or ""
            except Exception:
                msg = ""
            if e.code == 401:
                raise Errore("La chiave dell'IA non è valida: controllala nella gestione")
            if e.code in (402, 403) or "credit" in msg.lower():
                raise Errore("L'IA non risponde per credito o permessi dell'account Anthropic (%s)" % (msg[:80] or e.code))
            raise Errore("L'IA ha risposto con un errore %s %s" % (e.code, msg[:80]))
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise Errore("L'IA non risponde (%s)" % getattr(e, "reason", e))
        return "".join(c.get("text") or "" for c in (d.get("content") or []) if c.get("type") == "text")

    def giudizio_ia(self, brano):
        """(simile, motivo) secondo l'IA, o None se è spenta, non serve o non risponde."""
        if not self.ia_attiva() or not brano or not brano.get("uri"):
            return None
        pl = self.stato["playlist"]
        if brano["uri"] in (pl.get("ia_perdonati") or []) or self.nella_principale(brano):
            return None
        esempi = list((self.ban or {}).get("esempi") or [])[:120]
        descrizione = (self.regole.get("ia_descrizione") or "").strip()
        firma = hashlib.sha256(json.dumps([esempi, descrizione]).encode("utf-8")).hexdigest()[:10]
        chiave = brano["uri"] + "|" + firma
        if chiave in self.cache_ia:
            return self.cache_ia[chiave]
        sistema = ("Fai da filtro musicale per il jukebox dello SWIG, un cocktail bar del Vomero a Napoli. "
                   "Il proprietario ha bannato alcuni brani e a volte descrive cosa non vuole sentire. "
                   "Devi dire se il brano chiesto da un cliente è simile ai bannati: stesso genere o filone, "
                   "stesso artista o artisti molto vicini, altre versioni, parodie o rifacimenti degli stessi brani, "
                   "oppure se rientra in quello che il proprietario ha scritto di non volere. "
                   "Se non conosci il brano o hai dubbi, rispondi che non è simile: meglio lasciar passare "
                   "un brano che bannarne uno giusto. Rispondi solo con un JSON su una riga: "
                   '{"simile": true oppure false, "motivo": "al massimo 12 parole in italiano"}')
        righe = ["Brani bannati:"] + ["- " + e for e in esempi] if esempi else ["Nessun brano bannato per ora."]
        if descrizione:
            righe += ["", "Cosa il proprietario non vuole sentire: " + descrizione[:600]]
        righe += ["", "Brano chiesto: «%s» di %s%s." % (brano.get("nome") or "", ", ".join(brano.get("artisti") or []),
                                                       (" (album: %s)" % brano["album"]) if brano.get("album") else "")]
        try:
            testo = self.chiama_ia(sistema, "\n".join(righe))
            m = re.search(r"\{.*\}", testo, re.S)
            d = json.loads(m.group(0)) if m else {}
            esito = (d.get("simile") is True, re.sub(r"\s+", " ", str(d.get("motivo") or "")).strip()[:120])
        except Errore as e:
            with self.lock:
                if self.errore_ia != e.messaggio:
                    log.warning("IA: %s", e.messaggio)
                self.errore_ia = e.messaggio
            return None
        except Exception as e:
            log.warning("IA: risposta non capita (%s)", e)
            return None
        with self.lock:
            self.errore_ia = None
            if len(self.cache_ia) > 3000:
                self.cache_ia = {}
            self.cache_ia[chiave] = esito
            self.decisioni_ia.insert(0, {"ora": ora_locale(adesso()), "uri": brano["uri"], "nome": brano.get("nome"),
                                         "artisti": brano.get("artisti"), "simile": esito[0], "motivo": esito[1]})
            del self.decisioni_ia[40:]
        log.info("IA: %s - %s -> %s (%s)", brano.get("nome"), ", ".join(brano.get("artisti") or []),
                 "simile" if esito[0] else "ok", esito[1])
        return esito

    def giudizio_dedica(self, testo, nome, brano):
        """(ok, motivo) per una dedica. Regole fisse, parole vietate, poi Claude se c'è la chiave."""
        if regola_dedica(testo):
            return False, "niente " + regola_dedica(testo)
        p = parola_vietata(testo) or (parola_vietata(nome) if nome else None)
        if p:
            return False, "parola non adatta (%s)" % p
        if not self.config.get("chiave_ia"):
            return True, "elenco di parole"
        chiave = norm(testo)
        if chiave in self.cache_dediche:
            return self.cache_dediche[chiave]
        sistema = ("Fai da filtro per le dediche che i clienti dello SWIG, un cocktail bar del Vomero a Napoli, "
                   "mandano insieme a una canzone: la dedica compare in grande sugli schermi del locale. "
                   "Rifiuta: parolacce e volgarità anche camuffate, abbreviate o in dialetto napoletano, bestemmie, "
                   "insulti, prese in giro o frasi che mettono in imbarazzo qualcuno (anche se sembrano scherzi), "
                   "riferimenti sessuali, droghe, violenza, politica, religione, discriminazioni, pubblicità, "
                   "dati personali (numeri, indirizzi, profili social). Accetta: auguri, dediche affettuose o "
                   "romantiche ma pulite, frasi simpatiche, saluti, nomi propri, emoji. Nel dubbio rifiuta. "
                   "Rispondi solo con un JSON su una riga: "
                   '{"ok": true oppure false, "motivo": "al massimo 8 parole in italiano"}')
        righe = ["Dedica: «%s»" % testo]
        if nome:
            righe.append("Firmata da: «%s»" % nome)
        righe.append("Canzone: «%s» di %s" % (brano.get("nome") or "", ", ".join(brano.get("artisti") or [])))
        try:
            risposta = self.chiama_ia(sistema, "\n".join(righe))
            m = re.search(r"\{.*\}", risposta, re.S)
            d = json.loads(m.group(0)) if m else {}
            if not isinstance(d.get("ok"), bool):
                raise ValueError("risposta senza ok")
            esito = (d["ok"], re.sub(r"\s+", " ", str(d.get("motivo") or "")).strip()[:80] or ("ok" if d["ok"] else "non adatta"))
        except Errore as e:
            with self.lock:
                self.errore_ia = e.messaggio
            log.warning("IA dediche: %s", e.messaggio)
            return True, "solo elenco di parole (IA non disponibile)"
        except Exception as e:
            log.warning("IA dediche: risposta non capita (%s)", e)
            return True, "solo elenco di parole (IA non disponibile)"
        with self.lock:
            if len(self.cache_dediche) > 2000:
                self.cache_dediche = {}
            self.cache_dediche[chiave] = esito
        return esito

    def nota_dedica(self, r_id, brano, chi, testo, ok, motivo):
        with self.lock:
            self.dediche.insert(0, {"ora": ora_locale(adesso()), "richiesta": r_id, "nome": brano.get("nome"),
                                    "artisti": brano.get("artisti"), "chi": chi, "testo": testo, "ok": ok, "motivo": motivo})
            del self.dediche[60:]

    def togli_dedica(self, rid):
        with self.lock:
            trovata = False
            for r in list(self.stato["coda"]) + ([self.in_onda] if self.in_onda else []):
                if r and r.get("id") == rid and r.get("dedica"):
                    r["dedica"] = None
                    trovata = True
            for d in self.dediche:
                if d.get("richiesta") == rid and d.get("ok"):
                    d["ok"] = False
                    d["motivo"] = "tolta dalla gestione"
            self.salva()
        if not trovata:
            raise Errore("Dedica non trovata: il brano è già passato?", 404)
        return "Dedica tolta"

    def perdona_ia(self, uri):
        with self.lock:
            pl = self.stato["playlist"]
            lista = pl.setdefault("ia_perdonati", [])
            if uri and uri not in lista:
                lista.append(uri)
                del lista[:-500]
            for x in self.decisioni_ia:
                if x["uri"] == uri:
                    x["perdonato"] = True
            self.salva()
        return "Perdonato: l'IA non lo blocca più"

    def banna(self, brano):
        """Aggiunge un brano alla playlist dei bannati su Spotify e lo toglie dalla coda."""
        if not brano or not brano.get("uri"):
            raise Errore("Non so quale brano bannare")
        if not self.permesso_playlist():
            raise Errore("Per bannare ricollega Spotify dal Mac del jukebox: serve un permesso in più.")
        pid = self.playlist_bannati()
        if brano["uri"] not in ((self.ban or {}).get("uri") or set()):
            st, d = self.sp.chiama("POST", "/playlists/%s/items" % pid, corpo={"uris": [brano["uri"]]})
            if st == 404:
                with self.lock:
                    self.stato["playlist"]["bannati"] = None
                    self.salva()
                raise Errore("La playlist dei bannati non c'è più: riprova e ne creo una nuova", 502)
            if st not in (200, 201):
                raise Errore(Spotify.messaggio_errore(st, d, "Spotify non ha aggiunto il brano ai bannati"), 502)
        with self.lock:
            self.aggiungi_a_ban(brano)
            tolti = self.togli_bannati_dalla_coda()
            self.salva()
        log.info("Bannato dalla gestione: %s - %s", brano.get("nome"), ", ".join(brano.get("artisti") or []))
        return tolti

    # --- classifica DJ (1.10) -----------------------------------------------

    def punti_dj(self):
        """I punti in uso: quelli predefiniti, cambiati dalla gestione dove Spin li ha cambiati."""
        p = dict(PUNTI_DJ)
        for k, v in (self.regole.get("punti_dj") or {}).items():
            if k in p:
                try:
                    p[k] = max(-100, min(100, int(v)))
                except (TypeError, ValueError):
                    pass
        return p

    def dj(self, gid, crea=True):
        d = self.stato["dj"].get(gid)
        if d is None and crea:
            d = self.stato["dj"][gid] = {"nome": "", "chiave": "", "totale": 0, "serate": {}, "storia": [],
                                         "ultima": adesso()}
        return d

    def dj_serata(self):
        """I contatori della serata per i limiti sui voti (si azzerano alle 6 del mattino)."""
        s = serata_di()
        x = self.stato["dj_serata"]
        if x.get("serata") != s:
            x = self.stato["dj_serata"] = {"serata": s, "coppie": {}, "dati": {}}
        return x

    def dj_punti(self, gid, valore, motivo, brano=None):
        """Aggiunge (o toglie) punti al DJ di un telefono. Restituisce i punti dati davvero."""
        if not gid or not valore or not self.regole.get("classifica_dj", True):
            return 0
        with self.lock:
            d = self.dj(gid)
            s = serata_di()
            d["totale"] = d.get("totale", 0) + valore
            d["serate"][s] = d["serate"].get(s, 0) + valore
            for k in sorted(d["serate"])[:-120]:
                del d["serate"][k]
            d["ultima"] = adesso()
            d["storia"].insert(0, [int(adesso()), valore, motivo, ((brano or {}).get("nome") or "")[:80]])
            del d["storia"][20:]
            self.salva()
        return valore

    def dj_voto(self, r, votante, aggiunto):
        """Punti per un voto dato (o tolto) al brano r. Restituisce i punti del votante."""
        autore = r.get("ospite")
        if not autore or not votante or autore == votante or r.get("dj_chiuso") or r.get("stato") == "passato":
            return 0
        p = self.punti_dj()
        with self.lock:
            x = self.dj_serata()
            coppia = impronta(votante) + "|" + impronta(autore)
            hv = impronta(votante)
            contati = r.setdefault("voti_dj", [])
            dati = r.setdefault("voti_dati_dj", [])
            mio = 0
            if aggiunto:
                if votante not in contati and len(contati) < DJ_VOTI_PER_BRANO and x["coppie"].get(coppia, 0) < DJ_VOTI_STESSO:
                    contati.append(votante)
                    x["coppie"][coppia] = x["coppie"].get(coppia, 0) + 1
                    r["dj_punti"] = r.get("dj_punti", 0) + self.dj_punti(autore, p["voto_ricevuto"], "voto ricevuto", r)
                if votante not in dati and x["dati"].get(hv, 0) < DJ_VOTI_DATI:
                    dati.append(votante)
                    x["dati"][hv] = x["dati"].get(hv, 0) + 1
                    mio = self.dj_punti(votante, p["voto_dato"], "voto dato", r)
            else:
                if votante in contati:
                    contati.remove(votante)
                    x["coppie"][coppia] = max(0, x["coppie"].get(coppia, 0) - 1)
                    r["dj_punti"] = r.get("dj_punti", 0) + self.dj_punti(autore, -p["voto_ricevuto"], "voto tolto", r)
                if votante in dati:
                    dati.remove(votante)
                    x["dati"][hv] = max(0, x["dati"].get(hv, 0) - 1)
                    mio = self.dj_punti(votante, -p["voto_dato"], "voto tolto", r)
            self.salva()
        return mio

    def dj_annulla(self, r, penalita=0, motivo="annullato"):
        """Annulla i punti di una richiesta (ritirata, tolta o bannata) e aggiunge l'eventuale penalità. Una volta sola."""
        if not r or r.get("dj_chiuso") or not r.get("ospite"):
            return
        with self.lock:
            r["dj_chiuso"] = True
            totale = penalita - r.get("dj_punti", 0)
            r["dj_punti"] = 0
            if totale:
                self.dj_punti(r["ospite"], totale, motivo, r)
            self.salva()

    def controlla_nome_dj(self, nome, gid):
        """(nome, chiave) se il nome DJ va bene, altrimenti Errore: corto, lungo, vietato o già di un altro."""
        nome = pulisci_nome(nome)
        chiave = chiave_nome(nome)
        if len(nome) > NOME_DJ_MAX:
            raise Errore("Il nome DJ può avere al massimo %d caratteri" % NOME_DJ_MAX, 400, {"nome": True})
        if len(chiave) < NOME_DJ_MIN:
            raise Errore("Il nome DJ deve avere almeno %d lettere o numeri" % NOME_DJ_MIN, 400, {"nome": True})
        if not re.fullmatch(r"[\w .'&\-]+", nome):
            raise Errore("Nel nome DJ usa solo lettere, numeri, spazi e . ' & -", 400, {"nome": True})
        if self.nome_vietato(nome) or chiave in NOMI_RISERVATI or chiave in self.stato.get("dj_nomi_tolti", []):
            raise Errore("Scegli un altro nome", 400, {"nome": True})
        with self.lock:
            for g, d in self.stato["dj"].items():
                if g != gid and d.get("chiave") == chiave:
                    raise Errore("«%s» è già il nome di un altro DJ: scegline un altro" % d.get("nome"), 409,
                                 {"nome": True, "nome_preso": True})
        return nome, chiave

    def registra_nome_dj(self, gid, nome):
        """Dà il nome (già controllato) al DJ di un telefono. Al massimo 6 cambi di nome all'ora."""
        chiave = chiave_nome(nome)
        with self.lock:
            d = self.dj(gid)
            if d.get("chiave") == chiave and d.get("nome") == nome:
                return nome
            cambi = [t for t in d.get("cambi") or [] if t > adesso() - 3600]
            if d.get("nome") and len(cambi) >= 6:
                raise Errore("Hai cambiato nome troppe volte: riprova tra un po'", 429, {"nome": True})
            cambi.append(adesso())
            d.update({"nome": nome, "chiave": chiave, "cambi": cambi, "ultima": adesso()})
            self.stato["ospiti"].setdefault(gid, {})["nome"] = nome
            self.salva()
        return nome

    def imposta_nome_dj(self, gid, nome):
        nome = self.controlla_nome_dj(nome, gid)[0]
        return self.registra_nome_dj(gid, nome)

    def righe_dj(self, quale):
        """Tutti i DJ con un nome, in ordine di punti: (punti, gid, dj). «stasera» solo chi ha fatto qualcosa stasera."""
        s = serata_di()
        righe = []
        for g, d in self.stato["dj"].items():
            if not d.get("nome") or d.get("escluso"):
                continue
            if quale == "stasera":
                if s not in d.get("serate", {}):
                    continue
                punti = d["serate"][s]
            else:
                punti = d.get("totale", 0)
            righe.append((punti, d.get("ultima", 0), g, d))
        righe.sort(key=lambda x: (-x[0], x[1]))
        fuori, pos, prec = [], 0, None
        for k, (punti, _, g, d) in enumerate(righe):
            if punti != prec:
                pos, prec = k + 1, punti
            fuori.append({"pos": pos, "nome": d["nome"], "punti": punti, "id": impronta(g)[:10], "gid": g})
        return fuori

    def classifica_dj(self, quale, n=10):
        return [{k: v for k, v in x.items() if k != "gid"} for x in self.righe_dj(quale)[:n]]

    def io_dj(self, gid):
        with self.lock:
            d = self.stato["dj"].get(gid) or {}
            s = serata_di()
            io = {"id": impronta(gid)[:10], "nome": d.get("nome") or "", "stasera": d.get("serate", {}).get(s, 0),
                  "totale": d.get("totale", 0), "pos_stasera": None, "pos_sempre": None, "escluso": bool(d.get("escluso"))}
            if d.get("nome") and not d.get("escluso"):
                for quale, campo in (("stasera", "pos_stasera"), ("sempre", "pos_sempre")):
                    io[campo] = next((x["pos"] for x in self.righe_dj(quale) if x["gid"] == gid), None)
            inizio = time.mktime(time.strptime(s, "%Y-%m-%d")) + 6 * 3600
            io["storia"] = [{"ora": ora_locale(t), "punti": v, "motivo": m, "brano": b}
                            for t, v, m, b in (d.get("storia") or []) if t >= inizio][:8]
            io["premi"] = self.stato_premi(gid)
            return io

    def vista_dj(self, gid=None):
        with self.lock:
            v = {"attiva": bool(self.regole.get("classifica_dj", True)), "serata": serata_di(), "punti": self.punti_dj(),
                 "limiti": {"voti_per_brano": DJ_VOTI_PER_BRANO, "voti_stesso": DJ_VOTI_STESSO, "voti_dati": DJ_VOTI_DATI},
                 "nome_min": NOME_DJ_MIN, "nome_max": NOME_DJ_MAX,
                 "stasera": self.classifica_dj("stasera"), "sempre": self.classifica_dj("sempre"), "versione": VERSIONE,
                 "premi": self.premi_attivi() and [dict(p, soglia=s) for p, s in self.soglie_premi() if s > 0] or []}
            if gid:
                v["io"] = self.io_dj(gid)
            return v

    def vista_dj_gestione(self):
        with self.lock:
            def riga(x):
                d = self.stato["dj"][x["gid"]]
                return {"id": x["id"], "pos": x["pos"], "nome": x["nome"], "punti": x["punti"], "totale": d.get("totale", 0),
                        "storia": [{"ora": ora_locale(t), "punti": v, "motivo": m, "brano": b} for t, v, m, b in d.get("storia", [])[:6]]}
            esclusi = [{"id": impronta(g)[:10], "nome": d.get("nome"), "totale": d.get("totale", 0)}
                       for g, d in self.stato["dj"].items() if d.get("escluso")]
            return {"attiva": bool(self.regole.get("classifica_dj", True)), "punti": self.punti_dj(), "predefiniti": dict(PUNTI_DJ),
                    "stasera": [riga(x) for x in self.righe_dj("stasera")[:30]],
                    "sempre": [riga(x) for x in self.righe_dj("sempre")[:30]], "esclusi": esclusi,
                    "nomi_tolti": len(self.stato.get("dj_nomi_tolti", []))}

    def azione_dj(self, nome, id_dj):
        with self.lock:
            g = next((g for g in self.stato["dj"] if impronta(g)[:10] == id_dj), None)
            if not g:
                raise Errore("DJ non trovato", 404)
            d = self.stato["dj"][g]
            if nome == "dj_escludi":
                d["escluso"] = True
                msg = "%s non compare più in classifica" % (d.get("nome") or "Il DJ")
            elif nome == "dj_riammetti":
                d["escluso"] = False
                msg = "%s è di nuovo in classifica" % (d.get("nome") or "Il DJ")
            else:
                vecchio = d.get("nome") or ""
                if d.get("chiave") and d["chiave"] not in self.stato["dj_nomi_tolti"]:
                    self.stato["dj_nomi_tolti"].append(d["chiave"])
                    del self.stato["dj_nomi_tolti"][:-500]
                d["nome"], d["chiave"] = "", ""
                info = self.stato["ospiti"].get(g)
                if info:
                    info["nome"] = ""
                for r in self.stato["coda"]:
                    if r.get("ospite") == g:
                        r["chi"] = None
                msg = "Nome «%s» tolto: nessuno potrà più usarlo" % vecchio
            self.salva()
        return msg

    # --- aperture (1.11) ------------------------------------------------------

    def nota_apertura(self, campo, t=None, chi=None):
        """Segna l'orario di una serata (il primo, tranne «aperto» che si può ripetere). Conta dalle 15 a mezzanotte."""
        t = t or adesso()
        ora = time.localtime(t)
        if not (15 <= ora.tm_hour <= 23):
            return False
        s = serata_di(t)
        hhmm = time.strftime("%H:%M", ora)
        with self.lock:
            tutte = self.stato["aperture"]
            a = tutte.setdefault(s, {})
            if campo != "aperto" and a.get(campo):
                return False
            a[campo] = hhmm
            if chi is not None:
                a["chi"] = chi
            a["da_inviare"] = True
            for k in sorted(tutte)[:-400]:
                del tutte[k]
            self.salva()
        log.info("Apertura della serata %s: %s alle %s%s", s, campo, hhmm, " (%s)" % chi if chi else "")
        self.aperture_sveglia.set()
        return True

    def siamo_aperti(self, chi):
        # 1.16: il tasto non c'è più (Spin, 21/11/2026): l'orario lo prende il jukebox da solo
        raise Errore("Non serve più: l'orario di apertura lo segna il jukebox da solo")
        chi = next((s for s in SOCI if s.lower() == chi.strip().lower()), "")
        ora = time.localtime(adesso())
        if not (12 <= ora.tm_hour <= 23):
            raise Errore("«Siamo aperti» si segna dal pomeriggio a mezzanotte")
        self.nota_apertura("aperto", chi=chi)
        return "Segnato: aperti alle %s%s" % (time.strftime("%H:%M", ora), " (%s)" % chi if chi else "")

    def orario_apertura(self, a):
        """L'orario che vale per la serata: il primo tra Mac acceso, musica partita e «Siamo aperti»."""
        orari = [a.get(k) for k in ("acceso", "musica", "aperto") if a.get(k)]
        return min(orari) if orari else None

    def giudizio_apertura(self, hhmm):
        if not hhmm:
            return None
        m = lambda x: int(x[:2]) * 60 + int(x[3:5])
        entro, apertura = self.regole.get("aperture_entro") or "18:15", self.regole.get("aperture_apertura") or "18:30"
        if m(hhmm) <= m(entro):
            return "puntuale"
        if m(hhmm) <= m(apertura):
            return "al limite"
        return "+%d min" % (m(hhmm) - m(apertura))

    def vista_aperture(self):
        with self.lock:
            tutte = self.stato["aperture"]
            righe = []
            for s in sorted(tutte, reverse=True)[:21]:
                a = tutte[s]
                acc = self.orario_apertura(a)
                tm = time.strptime(s, "%Y-%m-%d")
                righe.append({"serata": s, "giorno": ("lun", "mar", "mer", "gio", "ven", "sab", "dom")[tm.tm_wday] + time.strftime(" %d/%m", tm),
                              "acceso": a.get("acceso"), "musica": a.get("musica"), "aperto": a.get("aperto"),
                              "chi": a.get("chi") or "", "vale": acc, "giudizio": self.giudizio_apertura(acc),
                              "inviato": not a.get("da_inviare")})
            return {"righe": righe, "soci": list(SOCI), "gestionale": bool(self.regole.get("aperture_gestionale", True)),
                    "entro": self.regole.get("aperture_entro"), "apertura": self.regole.get("aperture_apertura"),
                    "errore": self.aperture_errore}

    def wix_http(self, percorso, corpo, token=None):
        intestazioni = {"Content-Type": "application/json", "User-Agent": "SWIG-Jukebox/" + VERSIONE}
        if token:
            intestazioni["Authorization"] = token
        req = urllib.request.Request(WIX_API + percorso, data=json.dumps(corpo).encode("utf-8"), headers=intestazioni,
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20, context=self.sp.ctx) as r:
                return r.status, json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode("utf-8") or "{}")
            except ValueError:
                return e.code, {}

    def wix_token(self):
        """Token di visitatore anonimo del sito (lo stesso client dei cuori del sito), rinnovato quando scade."""
        if self.wix["token"] and adesso() < self.wix["scade"] - 60:
            return self.wix["token"]
        rt = self.stato.get("wix_rt")
        for corpo in ([{"clientId": WIX_CLIENTE, "grantType": "refresh_token", "refreshToken": rt}] if rt else []) + \
                [{"clientId": WIX_CLIENTE, "grantType": "anonymous"}]:
            st, d = self.wix_http("/oauth2/token", corpo)
            if st == 200 and d.get("access_token"):
                with self.lock:
                    self.wix = {"token": d["access_token"], "scade": adesso() + int(d.get("expires_in") or 3600)}
                    if d.get("refresh_token"):
                        self.stato["wix_rt"] = d["refresh_token"]
                        self.salva()
                return self.wix["token"]
        raise Errore("Wix non dà l'accesso (%s)" % st, 502)

    def invia_aperture(self):
        """Manda a Wix le serate con orari nuovi. Restituisce quante ne ha mandate."""
        with self.lock:
            da = [(s, dict(a)) for s, a in sorted(self.stato["aperture"].items()) if a.get("da_inviare")][-10:]
        n = 0
        for s, a in da:
            dati = {"serata": s, "acceso": a.get("acceso") or "", "musica": a.get("musica") or "",
                    "aperto": a.get("aperto") or "", "chi": a.get("chi") or "", "vale": self.orario_apertura(a) or "",
                    "jukebox": self.config.get("id_jukebox") or "", "versione": VERSIONE}
            st, d = self.wix_http("/wix-data/v2/items", {"dataCollectionId": COLLEZIONE_APERTURE, "dataItem": {"data": dati}},
                                  self.wix_token())
            if st == 401:
                self.wix["token"] = None
                st, d = self.wix_http("/wix-data/v2/items", {"dataCollectionId": COLLEZIONE_APERTURE, "dataItem": {"data": dati}},
                                      self.wix_token())
            if st not in (200, 201):
                raise Errore("Wix non ha salvato l'apertura (%s): %s" % (st, str((d or {}).get("message") or "")[:80]), 502)
            with self.lock:
                x = self.stato["aperture"].get(s)
                if x is not None and all(x.get(k) == a.get(k) for k in ("acceso", "musica", "aperto", "chi")):
                    x["da_inviare"] = False
                    self.salva()
            n += 1
        return n

    def ciclo_aperture(self):
        self.nota_apertura("acceso", self.avviato)
        while not self.ferma.is_set():
            attesa = 60
            try:
                if self.invia_aperture():
                    log.info("Orari di apertura mandati al gestionale")
                with self.lock:
                    self.aperture_errore = None
            except Errore as e:
                with self.lock:
                    if self.aperture_errore != e.messaggio:
                        log.warning("Aperture: %s", e.messaggio)
                    self.aperture_errore = e.messaggio
                attesa = 600
            except Exception as e:
                log.exception("Errore nelle aperture")
                with self.lock:
                    self.aperture_errore = str(e)[:120]
                attesa = 600
            self.aperture_sveglia.wait(attesa)
            self.aperture_sveglia.clear()

    # --- premi dei DJ (1.11) -------------------------------------------------

    def premi_attivi(self):
        return bool(self.regole.get("premi_dj", True)) and bool(self.regole.get("classifica_dj", True))

    def soglie_premi(self):
        """[(premio, soglia)]: la soglia della gestione se Spin l'ha cambiata (0 = premio spento)."""
        s = self.regole.get("premi_soglie") or {}
        fuori = []
        for p in PREMI_DJ:
            try:
                v = int(s.get(p["id"], p["soglia"]))
            except (TypeError, ValueError):
                v = p["soglia"]
            fuori.append((p, max(0, v)))
        return fuori

    def salto_possibile(self, t=None):
        """(True, None) se adesso un DJ può saltare il brano, altrimenti (False, motivo)."""
        t = t or adesso()
        p = self.player
        b = p.get("brano")
        if not (b and p.get("suona") and t - p.get("letto", 0) < 60):
            return False, "Non sta suonando niente"
        if self.in_onda and stesso_brano(self.in_onda, b):
            return False, "Sta suonando la richiesta di un altro: quella non si salta"
        progresso = p.get("progresso", 0) + (t - p["letto"]) * 1000
        if progresso < 15000:
            return False, "È appena partito: aspetta qualche secondo"
        if b.get("durata", 0) - progresso < 25000:
            return False, "Sta per finire: non serve saltarlo"
        sp = self.salto_premio
        if sp and t - sp["quando"] < PREMI_SALTO_PAUSA:
            resto = int(PREMI_SALTO_PAUSA - (t - sp["quando"]))
            return False, "Un DJ ha appena saltato un brano: riprova tra %d:%02d" % (resto // 60, resto % 60)
        return True, None

    def stato_premi(self, gid):
        if not self.premi_attivi():
            return []
        d = self.stato["dj"].get(gid) or {}
        s = serata_di()
        punti = d.get("serate", {}).get(s, 0)
        usati = (d.get("premi_usati") or {}).get(s) or []
        fuori = []
        for p, soglia in self.soglie_premi():
            if soglia <= 0:
                continue
            x = {"id": p["id"], "nome": p["nome"], "descr": p["descr"], "soglia": soglia, "mancano": max(0, soglia - punti)}
            if p["id"] in usati:
                x["stato"] = "usato"
            elif punti < soglia:
                x["stato"] = "bloccato"
            elif not d.get("nome") or d.get("escluso"):
                x["stato"] = "senza_nome"
            else:
                x["stato"] = "pronto"
                if p["id"] == "salta_brano":
                    x["ora"], x["motivo"] = self.salto_possibile()
                elif p["id"] == "salta_attesa":
                    x["ora"] = self.attesa_ospite(gid) > 0
                    x["motivo"] = None if x["ora"] else "Puoi già chiedere il prossimo: tienilo per dopo"
                else:
                    mie = [r for r in self.stato["coda"] if r.get("ospite") == gid and r["stato"] == "attesa"]
                    x["ora"] = bool(mie)
                    x["motivo"] = None if mie else "Prima metti un brano in coda"
            fuori.append(x)
        return fuori

    def usa_premio(self, gid, premio, rid=None, membro=None):
        """Un DJ usa un premio sbloccato. Restituisce il messaggio per il telefono."""
        if not membro:
            raise Errore("I premi del jukebox sono per chi entra con Google", 403, {"serve_google": True})
        with self.lock:
            x = next((p for p in self.stato_premi(gid) if p["id"] == premio), None)
            if not x:
                raise Errore("Premio non disponibile", 404)
            if x["stato"] == "usato":
                raise Errore("«%s» l'hai già usato stasera" % x["nome"])
            if x["stato"] == "bloccato":
                raise Errore("Ti mancano %d punti DJ per «%s»" % (x["mancano"], x["nome"]))
            if x["stato"] == "senza_nome":
                raise Errore("Per usare i premi scegli un nome DJ", 400, {"nome": True})
            d = self.dj(gid)
            s = serata_di()
            if premio == "salta_attesa":
                if self.attesa_ospite(gid) <= 0:
                    raise Errore("Puoi già chiedere il prossimo: tienilo per dopo")
                self.stato["ospiti"].setdefault(gid, {})["ultima"] = 0
                if self.regole.get("livelli", True):
                    self.stato["ospiti"][gid]["giro"] = {}   # 1.21: si apre subito un giro nuovo
                msg = "Fatto: puoi chiedere il prossimo brano adesso"
            elif premio == "salta_coda":
                mie = [r for r in self.stato["coda"] if r.get("ospite") == gid and r["stato"] == "attesa"]
                r = next((r for r in mie if r["id"] == rid), None) if rid else (mie[0] if mie else None)
                if not r:
                    raise Errore("Prima metti un brano in coda")
                if self.prossima() is r:
                    raise Errore("Il tuo brano è già il prossimo: tienilo per dopo")
                r["in_cima"] = adesso()
                r["premio"] = True
                self.ordina_coda()
                msg = "«%s» passa per primo" % r.get("nome")
            elif premio == "salta_brano":
                ok, motivo = self.salto_possibile()
                if not ok:
                    raise Errore(motivo)
                b = dict(self.player.get("brano") or {})
                self.salto_motivo = (b.get("uri"), "premio", adesso())
                self.salto_premio = {"chi": d.get("nome") or "", "brano": b.get("nome") or "", "quando": adesso()}
                msg = "Saltato «%s»" % b.get("nome")
            else:
                raise Errore("Premio non disponibile", 404)
            u = d.setdefault("premi_usati", {})
            for k in [k for k in u if k != s]:
                del u[k]
            u.setdefault(s, []).append(premio)
            self.salva()
        if premio == "salta_brano":
            try:
                self.salta_sfumando(self.salto_premio["chi"])
            except Errore:
                with self.lock:  # non è andato: il premio torna disponibile
                    u[s].remove(premio)
                    self.salto_premio = None
                    self.salva()
                raise
            self.evento("salto_premio")
            log.info("%s ha usato «Salta il brano» su %s", self.salto_premio["chi"], self.salto_premio["brano"])
        else:
            log.info("Premio %s usato", premio)
        self.sveglia.set()
        return msg

    # --- SWIG Radio (1.13) -----------------------------------------------------

    def radio_tocca(self):
        if not self.regole.get("radio_attiva", True):
            return False
        if self.radio_brani < int(self.regole.get("radio_ogni_brani") or 4):
            return False
        if adesso() - self.ultimo_annuncio < 120:
            return False  # c'è appena stato un annuncio: aspetta il brano dopo
        if self.calmo():
            return False  # 1.18: Spotify ci ha appena fermato, niente cambi di volume
        sp = self.salto_premio
        return not (sp and adesso() - sp["quando"] < 30)

    def happy_hour(self, t=None):
        tm = time.localtime(t or adesso())
        m = tm.tm_hour * 60 + tm.tm_min
        return HAPPY_HOUR[0] <= m < HAPPY_HOUR[1]

    def jingle_caricati(self):
        try:
            return sorted(os.path.join(JINGLE_DIR, n) for n in os.listdir(JINGLE_DIR)
                          if os.path.splitext(n)[1].lower() in JINGLE_EST and not n.startswith("."))
        except OSError:
            return []

    def testo_radio(self, m):
        """Il testo di un messaggio con i dati di stasera ({dj}, {punti}); None se mancano."""
        testo = m.get("testo") or ""
        if "{dj}" in testo or "{punti}" in testo:
            with self.lock:
                top = self.classifica_dj("stasera") if self.regole.get("classifica_dj", True) else []
            if not top or not top[0].get("punti"):
                return None
            testo = testo.replace("{dj}", top[0]["nome"]).replace("{punti}", str(top[0]["punti"]))
        return testo

    def prossimo_radio(self):
        """Il prossimo intervento: a giro jingle, promozione, jingle, informazione. Per i jingle, se Spin ne ha caricati,
        si usano i suoi."""
        hh = self.happy_hour()
        msgs = [m for m in self.regole.get("radio_messaggi") or [] if m.get("attivo", True)
                and (m.get("quando") == "sempre" or (m.get("quando") == "happy") == hh)]
        miei = self.jingle_caricati()
        # prima si evita di ripetere il tipo dell'ultimo intervento (se mancano le promozioni, niente due jingle di fila)
        for ripeti in (False, True):
            for k in range(len(RADIO_GIRO_TIPI)):
                tipo = RADIO_GIRO_TIPI[(self.radio_passo + k) % len(RADIO_GIRO_TIPI)]
                if tipo == self.radio_ultimo and not ripeti:
                    continue
                if tipo == "jingle" and miei:
                    f = miei[self.radio_jingle_i % len(miei)]
                    self.radio_jingle_i += 1
                    self.radio_passo += k + 1
                    self.radio_ultimo = tipo
                    return {"tipo": "jingle", "file": f, "testo": "Jingle: " + os.path.basename(f)}
                cand = [m for m in msgs if m.get("tipo") == tipo]
                for j in range(len(cand)):
                    i = self.radio_indici.get(tipo, 0)
                    self.radio_indici[tipo] = i + 1
                    testo = self.testo_radio(cand[i % len(cand)])
                    if testo:
                        self.radio_passo += k + 1
                        self.radio_ultimo = tipo
                        return {"tipo": tipo, "testo": testo}
        return None

    def cmd_suona(self, file):
        """afplay con il volume della voce scelto in gestione (20-150%)."""
        v = max(20, min(150, int(self.regole.get("voce_volume") or 100))) / 100.0
        return [SUONA_CMD, "-v", "%.2f" % v, file]

    def posizione(self, uri):
        """(ms dall'inizio, ms alla fine) del brano uri se sta suonando, altrimenti None."""
        p = self.player
        b = p.get("brano")
        if not (b and b.get("uri") == uri and p.get("suona")) or adesso() - p.get("letto", 0) > 60:
            return None
        pos = p.get("progresso", 0) + (adesso() - p.get("letto", 0)) * 1000
        return pos, b.get("durata", 0) - pos

    def sopra_la_musica(self, file, durata, vol):
        """1.17: la voce sopra la musica, come in radio. La musica scende piano (circa un secondo) fino al livello scelto
        in gestione, la voce parte mentre scende, poi la musica risale piano. Restituisce il codice di uscita di afplay."""
        q = ABBASSA_LIVELLI.get(self.regole.get("radio_abbassa") or "leggero", 0.5)
        giu, proc = False, None
        try:
            if isinstance(vol, int) and vol > 0:
                for i, f in enumerate(((1 + q) / 2, q)):
                    try:
                        if not self.volume(max(2, vol * f)):
                            break
                    except Errore:
                        break
                    giu = True
                    if i == 0:
                        proc = subprocess.Popen(self.cmd_suona(file), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                    time.sleep(0.4)
            if proc is None:
                proc = subprocess.Popen(self.cmd_suona(file), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                proc.communicate(timeout=durata + 15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                return 1
            return proc.returncode
        finally:
            if giu:
                try:
                    self.volume(vol * (q + (1 - q) * 0.55))
                    time.sleep(0.5)
                except Errore:
                    pass
                self.rimetti_volume(vol)

    def voce_radio(self):
        """Intervento della radio sopra il finale del brano che suona (1.17, prima era al cambio di brano): la voce
        è pronta prima, parte in modo da finire circa 10 secondi prima della fine e la musica si abbassa poco.
        Se il brano cambia o va in pausa prima, l'intervento salta e ci riprova al brano dopo."""
        if self.radio_in_attesa:
            return
        self.radio_in_attesa = True
        try:
            b = self.player.get("brano")
            uri = b and b.get("uri")
            if not uri:
                return
            m = self.prossimo_radio()
            if not m:
                return
            if m.get("file"):
                file = m["file"]
                try:
                    durata = durata_audio(file)
                except Exception:
                    durata = 20  # mp3 e simili: la durata non si legge da qui
                durata = min(165, durata)
            else:
                file, durata = self.genera_annuncio(m["testo"], sirena=True if m["tipo"] == "jingle" else "corta")
            while not self.ferma.is_set():
                x = self.posizione(uri)
                if not x:
                    log.info("Radio: il brano è cambiato prima del finale, l'intervento passa al prossimo")
                    return
                attesa = (x[1] / 1000.0) - (durata + RADIO_FINE_S + 1.5)
                if attesa <= 0:
                    break
                time.sleep(min(5.0, max(0.25, attesa)))
            if self.ferma.is_set() or not self.annuncio_lock.acquire(timeout=2):
                return
            try:
                if not self.posizione(uri):
                    return
                self.radio_brani = 0
                rc = self.sopra_la_musica(file, durata, self.player.get("volume"))
                with self.lock:
                    self.annunci_storia.insert(0, {"ora": ora_locale(adesso()), "testo": m["testo"], "origine": "radio · " + m["tipo"],
                                                   "ok": rc == 0, "errore": None if rc == 0 else "afplay non ha suonato"})
                    del self.annunci_storia[20:]
            finally:
                self.ultimo_annuncio = adesso()
                self.annuncio_lock.release()
                self.sveglia.set()
        except Exception as e:
            log.warning("Intervento della radio non riuscito: %s", e)
        finally:
            self.radio_in_attesa = False

    def prepara_radio(self):
        """Prepara in anticipo la voce dei messaggi fissi della radio (così quando tocca a loro sono pronti)."""
        for m in list(self.regole.get("radio_messaggi") or []):
            if not m.get("attivo", True) or "{" in (m.get("testo") or ""):
                continue
            try:
                self.genera_annuncio(m["testo"], sirena=True if m.get("tipo") == "jingle" else "corta")
            except Exception as e:
                log.info("Radio: voce non preparata (%s)", e)
                return

    def salva_jingle(self, nome, dati):
        base, est = os.path.splitext(os.path.basename(nome or ""))
        est = est.lower()
        if est not in JINGLE_EST:
            raise Errore("Carica un file audio: mp3, m4a, aac, wav o aiff")
        if not dati or len(dati) > JINGLE_MAX:
            raise Errore("Il file è vuoto o più grande di 15 MB")
        base = re.sub(r"[^\w \-.()]", "", base, flags=re.UNICODE).strip(" .")[:60] or "jingle"
        os.makedirs(JINGLE_DIR, exist_ok=True)
        if len(self.jingle_caricati()) >= 30:
            raise Errore("Ci sono già 30 jingle: togline qualcuno")
        f = os.path.join(JINGLE_DIR, base + est)
        k = 2
        while os.path.exists(f):
            f = os.path.join(JINGLE_DIR, "%s (%d)%s" % (base, k, est))
            k += 1
        with open(f + ".tmp", "wb") as out:
            out.write(dati)
        os.replace(f + ".tmp", f)
        log.info("Jingle caricato: %s", os.path.basename(f))
        return "Jingle caricato: " + os.path.basename(f)

    def file_jingle(self, nome):
        n = os.path.basename(nome or "")
        f = os.path.join(JINGLE_DIR, n)
        if not n or f not in self.jingle_caricati():
            raise Errore("Jingle non trovato", 404)
        return f

    def togli_jingle(self, nome):
        os.remove(self.file_jingle(nome))
        return "Jingle tolto"

    def vista_radio(self):
        with self.lock:
            return {"attiva": bool(self.regole.get("radio_attiva", True)), "ogni": int(self.regole.get("radio_ogni_brani") or 4),
                    "volume_voce": int(self.regole.get("voce_volume") or 100), "abbassa": self.regole.get("radio_abbassa") or "leggero",
                    "stile": "megafono" if self.regole.get("voce_stile") == "megafono" else "radio",
                    "messaggi": [dict(m) for m in self.regole.get("radio_messaggi") or []],
                    "predefiniti": RADIO_PREDEFINITI, "happy": self.happy_hour(),
                    "brani_dall_ultimo": self.radio_brani,
                    "jingle": [{"nome": os.path.basename(f), "kb": os.path.getsize(f) // 1024} for f in self.jingle_caricati()],
                    "voce_sistema": self.voce_annunci() == VOCE_SISTEMA,
                    "voce_usata": self.voce_annunci(), "voci_speaker": self.stato_voci()}

    def testo_richiesta(self, r):
        nome = (r.get("chi") or "").strip()
        frasi = FRASI_RICHIESTA if nome else FRASI_RICHIESTA_ANONIMA
        k = int(hashlib.sha1(str(r.get("id") or r.get("uri")).encode("utf-8")).hexdigest()[:6], 16) % len(frasi)
        return frasi[k].format(nome=nome)

    def prepara_voce_richiesta(self, r):
        try:
            self.genera_annuncio(self.testo_richiesta(r), sirena="corta")
        except Exception as e:
            log.info("Voce della richiesta non preparata: %s", e)

    def voce_richiesta(self, r):
        """È appena partita la richiesta di un cliente: il brano si abbassa, il megafono dice chi l'ha scelta
        e il brano torna su. Al massimo una ogni N minuti (regola annuncio_richieste_minuti, 0 = tutte)."""
        minuti = int(self.regole.get("annuncio_richieste_minuti") or 0)
        if minuti and adesso() - self.ultima_voce_richiesta < minuti * 60:
            return
        # 1.17: la voce va sopra l'inizio del brano, quando suona già da qualche secondo (non al cambio)
        b = self.player.get("brano")
        uri = b and b.get("uri")
        try:
            testo = self.testo_richiesta(r)
            file, durata = self.genera_annuncio(testo, sirena="corta")
        except Exception as e:
            log.warning("Voce della richiesta non riuscita: %s", e)
            return
        for _ in range(40):
            x = self.posizione(uri) if uri else None
            if not x or x[0] >= RICHIESTA_DOPO_S * 1000:
                break
            time.sleep(0.25)
        if uri and not self.posizione(uri):
            return  # la richiesta non suona più (saltata o in pausa)
        if not self.annuncio_lock.acquire(timeout=0.5):
            return  # c'è già un altro annuncio (per esempio la voce di un salto)
        try:
            self.ultima_voce_richiesta = self.ultimo_annuncio = adesso()
            rc = self.sopra_la_musica(file, durata, self.player.get("volume"))
            with self.lock:
                self.annunci_storia.insert(0, {"ora": ora_locale(adesso()), "testo": testo, "origine": "richiesta",
                                               "ok": rc == 0, "errore": None if rc == 0 else "afplay non ha suonato"})
                del self.annunci_storia[20:]
            self.evento("annuncio")
        except Exception as e:
            log.warning("Voce della richiesta non riuscita: %s", e)
        finally:
            self.annuncio_lock.release()
            self.sveglia.set()

    def volume(self, v):
        st, d = self.sp.chiama("PUT", "/me/player/volume", {"volume_percent": max(0, min(100, int(round(v))))})
        return st in (200, 202, 204)

    def calmo(self):
        """1.18: Spotify ci ha appena fermato (o ci sta fermando): niente chiamate che si possono rimandare."""
        return adesso() < self.sp.fermo_fino + CALMA_S

    def rimetti_volume(self, vol):
        """1.18: rimette il volume di prima; se Spotify non lo lascia fare se lo segna e ci riprova dal ciclo di Spotify."""
        try:
            if self.volume(vol):
                self.volume_da_rimettere = None
                return True
        except Errore:
            pass
        self.volume_da_rimettere = vol
        log.warning("Volume non rimesso a %s: ci riprovo appena Spotify lo lascia fare", vol)
        return False

    def salta_sfumando(self, chi):
        """«Salta il brano» di un DJ: la musica sfuma (1 secondo circa), Spotify passa al brano dopo, e il resto
        (voce del megafono e musica che torna su) lo fa un thread, così il telefono ha subito la risposta."""
        vol = self.player.get("volume")
        basso = None
        if isinstance(vol, int) and vol > 0:
            try:
                for f in (0.65, 0.4, ANNUNCI_ABBASSA):
                    if not self.volume(max(2, vol * f)):
                        break
                    time.sleep(0.3)
                else:
                    basso = vol
            except Errore:
                basso = None
        try:
            st, d = self.sp.chiama("POST", "/me/player/next")
            ok = st in (200, 202, 204)
        except Errore as e:
            st, d, ok = None, {"error": {"message": e.messaggio}}, False
        if not ok:
            if isinstance(vol, int) and vol > 0:
                self.rimetti_volume(vol)
            raise Errore(Spotify.messaggio_errore(st, d, "Spotify non salta il brano"), 502)
        voce = chi if self.regole.get("annuncio_salto", True) else None
        if voce or basso:
            threading.Thread(target=self.dopo_salto, args=(voce, basso), name="salto", daemon=True).start()

    def dopo_salto(self, chi, vol):
        """Dopo il salto: la voce dice chi è stato (se non c'è già un altro annuncio), poi la musica torna su piano."""
        try:
            if chi and self.annuncio_lock.acquire(timeout=2):
                try:
                    testo = random.choice(FRASI_SALTO).format(nome=chi)
                    esito = {}

                    def prepara():
                        try:
                            esito["ok"] = self.genera_annuncio(testo, sirena="corta")
                        except Exception as e:
                            esito["errore"] = e
                    g = threading.Thread(target=prepara, name="voce", daemon=True)
                    g.start()
                    g.join(3)
                    if g.is_alive() and vol:
                        try:
                            for f in (0.45, 0.7, 1.0):
                                self.volume(vol * f)
                                time.sleep(0.35)
                            g.join(240)
                            for f in (0.55, 0.35, ANNUNCI_ABBASSA):
                                self.volume(max(2, vol * f))
                                time.sleep(0.15)
                        except Errore:
                            pass
                    g.join(240)
                    if "ok" not in esito:
                        raise esito.get("errore") or Errore("La voce non è pronta")
                    file, durata = esito["ok"]
                    with self.lock:
                        self.annuncio = {"testo": testo, "inizio": adesso(), "fino": adesso() + durata + 4}
                    p = subprocess.run(self.cmd_suona(file), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=durata + 15)
                    with self.lock:
                        self.annunci_storia.insert(0, {"ora": ora_locale(adesso()), "testo": testo, "origine": "salto",
                                                       "ok": p.returncode == 0, "errore": None if p.returncode == 0 else "afplay non ha suonato"})
                        del self.annunci_storia[20:]
                finally:
                    self.annuncio_lock.release()
            elif vol:
                time.sleep(1.2)
        except Exception as e:
            log.warning("Annuncio del salto non riuscito: %s", e)
        finally:
            if vol:
                for f in (0.45, 0.7):
                    try:
                        self.volume(vol * f)
                    except Errore:
                        break
                    time.sleep(0.35)
                self.rimetti_volume(vol)
            self.sveglia.set()

    # --- annunci col megafono (1.11) ----------------------------------------

    def voci_italiane(self):
        """Le voci italiane del Mac (lette una volta da «say -v ?»)."""
        if self._voci is None:
            voci = []
            try:
                p = subprocess.run([SAY_CMD, "-v", "?"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
                for riga in p.stdout.decode("utf-8", "replace").splitlines():
                    m = re.match(r"^(.+?)\s{2,}([a-z]{2})[_-][A-Z]{2}\b", riga)
                    if m and m.group(2) == "it":
                        voci.append(m.group(1).strip())
            except (OSError, subprocess.TimeoutExpired):
                pass
            self._voci = voci
        return self._voci

    # --- voci da speaker (1.14) -------------------------------------------------

    def voce_neurale_pronta(self, vid):
        v = voce_neurale_info(vid)
        return bool(v) and cartella_pronta(cartella_motore()) and cartella_pronta(cartella_modello(v["modello"]))

    def comando_neurale(self, vid, ftesto, fuori):
        v = voce_neurale_info(vid)
        m = MODELLI_VOCE[v["modello"]]
        return [sys.executable, VOCE_NEURALE_PY, "--motore", cartella_motore(), "--modello", cartella_modello(v["modello"]),
                "--tipo", m["tipo"], "--sid", str(v["sid"]), "-f", ftesto, "-o", fuori]

    def stato_voci(self):
        motore = cartella_pronta(cartella_motore())
        scelta = self.regole.get("annunci_voce") or ""
        out = []
        with self.lock:
            scarico = {k: dict(s) for k, s in self.voci_scarico.items()}
        for v in VOCI_NEURALI:
            mid = v["modello"]
            s = scarico.get(mid) or {}
            pronta = motore and cartella_pronta(cartella_modello(mid))
            out.append({"id": PREFISSO_NEURALE + v["id"], "nome": v["nome"], "descr": v["descr"], "modello": mid,
                        "mb": MODELLI_VOCE[mid]["mb"] + (0 if motore else MOTORE_MB), "pronta": pronta,
                        "scarico": bool(s.get("scarico")) and not pronta, "percento": int(s.get("percento") or 0),
                        "errore": s.get("errore"), "in_uso": scelta == PREFISSO_NEURALE + v["id"]})
        return out

    def scarica_voce(self, vid):
        v = voce_neurale_info(vid)
        if not v:
            raise Errore("Voce sconosciuta")
        if self.voce_neurale_pronta(vid):
            return "La voce %s è già pronta" % v["nome"]
        mid = v["modello"]
        with self.lock:
            if any(s.get("scarico") for s in self.voci_scarico.values()):
                return "Sto già scaricando una voce: aspetta che finisca"
            self.voci_scarico[mid] = {"scarico": True, "percento": 0, "errore": None}
        threading.Thread(target=self._scarica_voce, args=(mid,), name="voci", daemon=True).start()
        mb = MODELLI_VOCE[mid]["mb"] + (0 if cartella_pronta(cartella_motore()) else MOTORE_MB)
        return "Scarico la voce %s (%d MB): ci vuole qualche minuto" % (v["nome"], mb)

    def _scarica_voce(self, mid):
        def avanti(p):
            with self.lock:
                self.voci_scarico[mid]["percento"] = max(0, min(99, int(p)))
        try:
            os.makedirs(VOCI_DIR, exist_ok=True)
            if not cartella_pronta(cartella_motore()):
                self.installa_motore(lambda p: avanti(p * 0.08))
            if not cartella_pronta(cartella_modello(mid)):
                self.installa_modello(mid, lambda p: avanti(8 + p * 0.87))
            avanti(96)
            self.prova_voce_neurale(mid)
            with self.lock:
                self.voci_scarico[mid] = {"scarico": False, "percento": 100, "errore": None}
            log.info("Voce da speaker pronta: %s", mid)
        except Exception as e:
            msg = e.messaggio if isinstance(e, Errore) else str(e)[:160]
            log.warning("Voce da speaker non scaricata (%s): %s", mid, msg)
            with self.lock:
                self.voci_scarico[mid] = {"scarico": False, "percento": 0, "errore": msg}

    def installa_motore(self, avanti):
        """Il motore delle voci (sherpa-onnx): due pacchetti di PyPI scompattati nella cartella delle voci, senza pip."""
        dest = cartella_motore()
        tmp = dest + ".nuovo"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        try:
            nomi = MOTORE_VOCI[:2]
            for i, nome in enumerate(nomi):
                req = urllib.request.Request("%s/%s/%s/json" % (PYPI_URL, nome, MOTORE_VOCI[2]), headers={"User-Agent": "SWIG-Jukebox/" + VERSIONE})
                try:
                    with urllib.request.urlopen(req, timeout=30, context=self.sp.ctx) as r:
                        d = json.loads(r.read().decode("utf-8"))
                except (urllib.error.URLError, OSError, ValueError) as e:
                    raise Errore("Non riesco a leggere PyPI (%s): controlla internet e riprova" % str(getattr(e, "reason", e))[:80], 502)
                cand = [u for u in d.get("urls") or [] if u.get("packagetype") == "bdist_wheel" and wheel_adatto(u.get("filename") or "")]
                if not cand:
                    raise Errore("Il motore delle voci non c'è per questo Mac (Python %d.%d, %s)" % (sys.version_info[0], sys.version_info[1], platform.machine()))
                cand.sort(key=lambda u: ("universal2" in u["filename"], u.get("size") or 0))
                u = cand[0]
                f = os.path.join(tmp, os.path.basename(u["filename"]))
                scarica_file(u["url"], f, self.sp.ctx, lambda p, i=i: avanti((i + p / 100.0) * 100.0 / len(nomi)), 120 * 1024 * 1024,
                             (u.get("digests") or {}).get("sha256") or "manca")
                with zipfile.ZipFile(f) as z:
                    for n in z.namelist():
                        if n.startswith("/") or ".." in n.replace("\\", "/").split("/"):
                            raise Errore("Pacchetto del motore strano")
                    z.extractall(tmp)
                os.remove(f)
            p = subprocess.run([sys.executable, VOCE_NEURALE_PY, "--motore", tmp, "--controlla"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            if p.returncode != 0:
                ultima = (p.stderr.decode("utf-8", "replace").strip().splitlines() or ["errore sconosciuto"])[-1]
                raise Errore("Il motore delle voci non parte su questo Mac: " + ultima[:140], 500)
            with open(os.path.join(tmp, ".pronto"), "w") as x:
                x.write(MOTORE_VOCI[2])
            shutil.rmtree(dest, ignore_errors=True)
            os.replace(tmp, dest)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def installa_modello(self, mid, avanti):
        info = MODELLI_VOCE[mid]
        base = os.path.join(VOCI_DIR, "modelli")
        os.makedirs(base, exist_ok=True)
        arch = os.path.join(base, info["archivio"] + ".tar.bz2")
        tmp = os.path.join(base, ".nuovo-" + mid)
        try:
            scarica_file("%s/%s.tar.bz2" % (MODELLI_URL, info["archivio"]), arch, self.sp.ctx, lambda p: avanti(p * 0.8))
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(tmp)
            try:
                with tarfile.open(arch, "r:bz2") as tf:
                    # solo file e cartelle normali, dentro la cartella (niente collegamenti né percorsi strani)
                    membri = [m for m in tf.getmembers()
                              if (m.isfile() or m.isdir()) and not m.name.startswith("/") and ".." not in m.name.split("/")]
                    tf.extractall(tmp, members=membri)
            except (tarfile.TarError, EOFError, OSError) as e:
                raise Errore("Archivio della voce rovinato (%s): riprova" % str(e)[:80])
            avanti(95)
            dentro = os.path.join(tmp, info["archivio"])
            if not (glob_onnx(dentro) and os.path.isfile(os.path.join(dentro, "tokens.txt")) and os.path.isdir(os.path.join(dentro, "espeak-ng-data"))):
                raise Errore("Nell'archivio della voce mancano dei file")
            with open(os.path.join(dentro, ".pronto"), "w") as x:
                x.write(info["archivio"])
            dest = cartella_modello(mid)
            shutil.rmtree(dest, ignore_errors=True)
            os.replace(dentro, dest)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            if os.path.exists(arch):
                os.remove(arch)

    def prova_voce_neurale(self, mid):
        """Una frase vera, per essere sicuri che la voce parli su questo Mac."""
        v = next(x for x in VOCI_NEURALI if x["modello"] == mid)
        with tempfile.TemporaryDirectory() as tmp:
            ft, fo = os.path.join(tmp, "t.txt"), os.path.join(tmp, "v.wav")
            with open(ft, "w", encoding="utf-8") as x:
                x.write("Prova della voce.")
            p = subprocess.run(self.comando_neurale(PREFISSO_NEURALE + v["id"], ft, fo), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=240)
            if p.returncode != 0 or not os.path.exists(fo):
                ultima = (p.stderr.decode("utf-8", "replace").strip().splitlines() or ["errore sconosciuto"])[-1]
                shutil.rmtree(cartella_modello(mid), ignore_errors=True)
                raise Errore("La voce non parla su questo Mac: " + ultima[:140], 500)
            campioni, _ = leggi_audio(fo)
            if max((abs(c) for c in campioni), default=0) < 0.01:
                shutil.rmtree(cartella_modello(mid), ignore_errors=True)
                raise Errore("La voce ha prodotto solo silenzio", 500)

    def togli_voce(self, vid):
        v = voce_neurale_info(vid)
        if not v:
            raise Errore("Voce sconosciuta")
        shutil.rmtree(cartella_modello(v["modello"]), ignore_errors=True)
        with self.lock:
            self.voci_scarico.pop(v["modello"], None)
        altre = [x["nome"] for x in VOCI_NEURALI if x["modello"] == v["modello"]]
        return "Tolta la voce " + " e ".join(altre)

    def voce_annunci(self):
        voci = self.voci_italiane()
        scelta = self.regole.get("annunci_voce") or ""
        if scelta == VOCE_SISTEMA:
            return VOCE_SISTEMA
        if scelta.startswith(PREFISSO_NEURALE) and self.voce_neurale_pronta(scelta):
            return scelta
        if scelta and scelta in voci:
            return scelta
        for v in VOCI_PREFERITE:
            if v in voci:
                return v
        return voci[0] if voci else ""

    def genera_annuncio(self, testo, sirena=None, voce=None):
        """Il file WAV dell'annuncio (fatto una volta e tenuto da parte) e la sua durata in secondi.
        voce: per ascoltare una voce diversa da quella scelta (la prova dalla gestione)."""
        with self.genera_lock:
            return self._genera_annuncio(testo, sirena, voce)

    def _genera_annuncio(self, testo, sirena=None, voce=None):
        testo = pulisci_annuncio(testo)
        if not testo:
            raise Errore("Scrivi il testo dell'annuncio")
        if voce and voce.startswith(PREFISSO_NEURALE):
            if not self.voce_neurale_pronta(voce):
                raise Errore("Questa voce non è ancora scaricata")
        else:
            voce = self.voce_annunci()
        if sirena is None:
            sirena = bool(self.regole.get("annunci_sirena", True))
        stile = "megafono" if self.regole.get("voce_stile") == "megafono" else "radio"
        chiave = hashlib.sha1(("%s|%s|%s|%s|%s" % (EFFETTO, voce, testo, sirena, stile)).encode("utf-8")).hexdigest()[:16]
        os.makedirs(ANNUNCI_DIR, exist_ok=True)
        fuori = os.path.join(ANNUNCI_DIR, chiave + ".wav")
        if os.path.exists(fuori):
            os.utime(fuori, None)
            return fuori, durata_audio(fuori)
        errore = "il comando say non risponde"
        campioni = sr = None
        with tempfile.TemporaryDirectory() as tmp:
            ftesto = os.path.join(tmp, "testo.txt")
            with open(ftesto, "w", encoding="utf-8") as f:
                f.write(testo)
            ftesto_n = os.path.join(tmp, "testo-neurale.txt")
            with open(ftesto_n, "w", encoding="utf-8") as f:
                f.write(rispella_neurale(testo))
            sr_voluto = 22050 if stile == "megafono" else 44100
            prove = [(voce, "voce.wav", ["--file-format=WAVE", "--data-format=LEI16@%d" % sr_voluto]), (voce, "voce.aiff", [])]
            if voce.startswith(PREFISSO_NEURALE):
                prove = [(voce, "voce.wav", [])]
            if voce == VOCE_SISTEMA or voce.startswith(PREFISSO_NEURALE):
                # se la voce di sistema non scrive l'audio (capita con alcune voci Siri) o la voce da speaker non va, si ripiega su Luca o Alice
                riserva = next((v for v in VOCI_PREFERITE if v in self.voci_italiane()), "")
                prove.append((riserva, "riserva.wav", ["--file-format=WAVE", "--data-format=LEI16@%d" % sr_voluto]))
            for v_, nome, formato in prove:
                f = os.path.join(tmp, nome)
                cmd = [SAY_CMD] + (["-v", v_] if v_ and v_ != VOCE_SISTEMA else []) + (["-r", "185"] if stile == "megafono" else []) + formato + ["-o", f, "-f", ftesto]
                if v_.startswith(PREFISSO_NEURALE):
                    cmd = self.comando_neurale(v_, ftesto_n, f)
                try:
                    p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=240 if v_.startswith(PREFISSO_NEURALE) else 60)
                except (OSError, subprocess.TimeoutExpired) as e:
                    errore = str(e)[:120]
                    continue
                if p.returncode != 0 or not os.path.exists(f) or os.path.getsize(f) < 200:
                    errore = ((p.stderr.decode("utf-8", "replace").strip().splitlines() or ["say non ha prodotto l'audio"])[-1])[:120]
                    if v_.startswith(PREFISSO_NEURALE):
                        log.warning("Voce da speaker non riuscita (%s): uso la voce del Mac", errore)
                    continue
                try:
                    campioni, sr = leggi_audio(f)
                except Exception as e:
                    errore = "audio illeggibile (%s)" % str(e)[:80]
                    continue
                if max((abs(c) for c in campioni), default=0) < 0.01:
                    campioni, errore = None, "la voce ha prodotto solo silenzio"
                    continue
                break
        if not campioni:
            raise Errore("La voce del Mac non funziona: " + errore, 500)
        audio = monta_annuncio(campioni, sr, sirena) if stile == "megafono" else monta_radio(campioni, sr, sirena)
        tmp = "%s.%d.tmp" % (fuori, threading.get_ident())
        scrivi_audio(tmp, audio, sr)
        os.replace(tmp, fuori)
        vecchi = sorted((os.path.join(ANNUNCI_DIR, n) for n in os.listdir(ANNUNCI_DIR) if n.endswith(".wav")),
                        key=os.path.getmtime)
        for f in vecchi[:-60]:
            try:
                os.remove(f)
            except OSError:
                pass
        return fuori, len(audio) / float(sr)

    def abbassa_musica(self):
        """Abbassa Spotify (o lo mette in pausa) per l'annuncio. Restituisce come rimetterlo, o None."""
        p = self.player
        if not p.get("suona") or adesso() - p.get("letto", 0) > 120:
            return None
        vol = p.get("volume")
        if (self.regole.get("annunci_modo") or "abbassa") == "abbassa" and isinstance(vol, int) and vol > 0:
            q = ABBASSA_LIVELLI.get(self.regole.get("radio_abbassa") or "leggero", 0.5)  # 1.17: come in radio, a scalini
            st = None
            for f in ((1 + q) / 2, q):
                st, d = self.sp.chiama("PUT", "/me/player/volume", {"volume_percent": max(2, int(round(vol * f)))})
                if st not in (200, 202, 204):
                    break
                time.sleep(0.4)
            if st in (200, 202, 204):
                time.sleep(0.3)
                return ("volume", vol)
            log.info("Spotify non si lascia abbassare (%s): metto in pausa per l'annuncio", st)
        st, d = self.sp.chiama("PUT", "/me/player/pause")
        if st in (200, 202, 204):
            time.sleep(0.5)
            return ("pausa", None)
        return None

    def rialza_musica(self, come):
        if not come:
            return
        if come[0] == "volume":
            q = ABBASSA_LIVELLI.get(self.regole.get("radio_abbassa") or "leggero", 0.5)
            try:
                self.sp.chiama("PUT", "/me/player/volume", {"volume_percent": max(2, int(round(come[1] * (q + (1 - q) * 0.55))))})
                time.sleep(0.5)
            except Errore:
                pass
            self.rimetti_volume(come[1])
        else:
            self.sp.chiama("PUT", "/me/player/play")
        self.sveglia.set()

    def fai_annuncio(self, testo, origine):
        """Prepara l'annuncio, abbassa la musica, lo suona dalle casse del Mac e rialza. True se è andato."""
        with self.annuncio_lock:
            ok, errore = False, None
            try:
                file, durata = self.genera_annuncio(testo)
                come = None
                try:
                    come = self.abbassa_musica()
                except Errore as e:
                    log.warning("Annuncio: non riesco ad abbassare la musica (%s)", e.messaggio)
                with self.lock:
                    self.annuncio = {"testo": pulisci_annuncio(testo), "inizio": adesso(), "fino": adesso() + durata + 6}
                try:
                    p = subprocess.run(self.cmd_suona(file), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=durata + 20)
                    ok = p.returncode == 0
                    if not ok:
                        errore = (p.stderr.decode("utf-8", "replace").strip() or "afplay non ha suonato")[:120]
                except (OSError, subprocess.TimeoutExpired) as e:
                    errore = str(e)[:120]
                finally:
                    try:
                        self.rialza_musica(come)
                    except Errore as e:
                        errore = errore or "Musica non rialzata: " + e.messaggio
                        log.warning("Annuncio: non riesco a rialzare la musica (%s)", e.messaggio)
            except Errore as e:
                errore = e.messaggio
            with self.lock:
                if not ok and self.annuncio:
                    self.annuncio["fino"] = min(self.annuncio["fino"], adesso() + 2)
                self.annunci_storia.insert(0, {"ora": ora_locale(adesso()), "testo": pulisci_annuncio(testo),
                                               "origine": origine, "ok": ok, "errore": errore})
                del self.annunci_storia[20:]
            self.ultimo_annuncio = adesso()
            if ok:
                self.evento("annuncio")
                log.info("Annuncio (%s): %s", origine, testo)
            else:
                log.warning("Annuncio non riuscito (%s): %s", origine, errore)
            return ok

    def annuncia(self, testo):
        """Annuncio a mano dalla gestione: parte appena possibile."""
        testo = pulisci_annuncio(testo)
        if not testo:
            raise Errore("Scrivi il testo dell'annuncio")
        with self.lock:
            if len(self.annunci_coda) >= 3:
                raise Errore("Ci sono già annunci in attesa: aspetta un momento")
            self.annunci_coda.append(testo)
        self.annunci_sveglia.set()
        return "Annuncio in arrivo"

    def lavora_annunci(self):
        with self.lock:
            testo = self.annunci_coda.pop(0) if self.annunci_coda else None
        if testo:
            self.fai_annuncio(testo, "a mano")
            return
        if not self.regole.get("annunci_attivi", True):
            return
        t = adesso()
        s = serata_di(t)
        giorno = str(time.strptime(s, "%Y-%m-%d").tm_wday + 1)
        da_fare = None
        with self.lock:
            tutti = self.stato["annunci_fatti"]
            for k in [k for k in tutti if k < serata_di(t - 3 * 86400)]:
                del tutti[k]
            fatti = tutti.setdefault(s, [])
            for a in self.regole.get("annunci") or []:
                if not a.get("attivo", True) or a.get("id") in fatti or giorno not in (a.get("giorni") or "1234567"):
                    continue
                m = momento_annuncio(a.get("quando"), s)
                if m is None or t < m:
                    continue
                fatti.append(a["id"])
                self.salva()
                if t - m > 180:
                    continue  # il jukebox era spento all'ora giusta: niente annunci in ritardo
                p = self.player
                if not (p.get("suona") and t - p.get("letto", 0) < 120):
                    log.info("Annuncio «%s» saltato: la musica è ferma", a["id"])
                    continue
                da_fare = a
                break
        if da_fare:
            self.fai_annuncio(da_fare["testo"], da_fare["quando"])

    def ciclo_annunci(self):
        while not self.ferma.is_set():
            try:
                self.lavora_annunci()
            except Exception:
                log.exception("Errore negli annunci")
            if self.annunci_coda:
                continue
            self.annunci_sveglia.wait(15)
            self.annunci_sveglia.clear()

    def vista_annunci(self):
        with self.lock:
            s = serata_di()
            fatti = self.stato["annunci_fatti"].get(s, [])
            prossimi = []
            for a in self.regole.get("annunci") or []:
                m = momento_annuncio(a.get("quando"), s)
                prossimi.append(dict(a, ora=ora_locale(m) if m else None, fatto=a.get("id") in fatti))
            disp = self.player.get("tipo_dispositivo")
            return {"attivi": bool(self.regole.get("annunci_attivi", True)), "elenco": prossimi,
                    "modo": self.regole.get("annunci_modo") or "abbassa", "sirena": bool(self.regole.get("annunci_sirena", True)),
                    "voce": self.regole.get("annunci_voce") or "", "voce_usata": self.voce_annunci(), "voci": self.voci_italiane(),
                    "neurali": [{"id": x["id"], "nome": x["nome"]} for x in self.stato_voci() if x["pronta"]],
                    "storia": [dict(x) for x in self.annunci_storia[:10]], "in_attesa": len(self.annunci_coda),
                    "frasi": FRASI_ANNUNCI, "max": ANNUNCIO_MAX,
                    "richieste": bool(self.regole.get("annuncio_richieste", True)),
                    "richieste_minuti": int(self.regole.get("annuncio_richieste_minuti") or 0),
                    "avviso": ("Spotify suona su «%s»: l'annuncio esce dalle casse del Mac del jukebox" % self.player.get("dispositivo"))
                    if disp and disp != "Computer" else None,
                    "predefiniti": ANNUNCI_PREDEFINITI}

    # --- giro della playlist (1.11) -----------------------------------------

    def giro_attivo(self):
        """Il jukebox sceglie lui i brani della playlist? Sì se la regola è accesa, Spotify suona la playlist
        principale e la playlist è già stata letta."""
        if not self.regole.get("giro_playlist", True) or not self.contesto_principale:
            return False
        c = self.pl_cache.get(self.principale() or "")
        return bool(c) and len(c.get("lista") or []) >= GIRO_MIN_BRANI

    def nota_giro_contesto(self, ctx):
        """Spotify suona la playlist principale? Mentre passano i brani messi in coda il contesto può mancare:
        allora resta com'era."""
        uri = (ctx or {}).get("uri") or ""
        if not uri:
            return
        pid = self.principale()
        dentro = bool(pid) and uri == "spotify:playlist:" + pid
        if dentro != self.contesto_principale:
            self.contesto_principale = dentro
            self.scaletta = []
            if not dentro:
                self.giro_inviato = None
            log.info("Giro della playlist: %s", "Spotify suona la playlist principale" if dentro else "Spotify suona altro, lascio fare a lui")

    def rinfresca_giro(self):
        """Rilegge la playlist principale ogni 25 minuti (dal thread delle playlist, non da quello di Spotify)."""
        if not self.regole.get("giro_playlist", True) or not self.collegato() or self.calmo():
            return
        pid = self.principale()
        if not pid:
            return
        c = self.pl_cache.get(pid)
        if c and adesso() - c["quando"] < 1500 and c.get("lista") is not None:
            return
        try:
            c = self.brani_playlist(pid, forza=True)
            with self.lock:
                self.giro_errore = None
            log.info("Playlist principale letta per il giro: %d brani", len(c.get("lista") or []))
        except Errore as e:
            with self.lock:
                self.giro_errore = "Non riesco a leggere la playlist principale: " + e.messaggio

    def fuori_dal_giro(self, h):
        g = self.stato["giro"]
        if h in g["esclusi"]:
            return "a mano"
        s = g["saltati"].get(h, 0)
        if s >= GIRO_FUORI_SALTI and s >= 2 * g["interi"].get(h, 0) and h not in g["riammessi"]:
            return "saltato spesso"
        return None

    def nota_fine_brano(self, prima, t):
        """È appena finito (o è stato saltato) il brano di prima: lo conta per il giro."""
        b = prima.get("brano")
        if not b or not b.get("durata") or not prima.get("letto"):
            return
        stimato = prima.get("progresso", 0) + ((t - prima["letto"]) * 1000 if prima.get("suona") else 0)
        motivo = self.salto_motivo
        self.salto_motivo = None
        if motivo and (motivo[0] != b.get("uri") or t - motivo[2] > 90):
            motivo = None
        h = chiave_giro(b["nome"], b["artisti"])
        with self.lock:
            g = self.stato["giro"]
            if stimato >= b["durata"] - SALTO_MARGINE_MS:
                g["interi"][h] = g["interi"].get(h, 0) + 1
            elif motivo and motivo[1] != "staff":
                return  # sblocco, «Suona ora», «Banna e salta», premio di un DJ: non è un giudizio sul brano
            elif stimato < b["durata"] * 0.85 and t - prima["letto"] < 45 and self.contesto_principale:
                g["saltati"][h] = g["saltati"].get(h, 0) + 1
                if g["saltati"][h] >= GIRO_FUORI_SALTI and h in g["riammessi"] and g["saltati"][h] >= 2 * GIRO_FUORI_SALTI:
                    g["riammessi"].remove(h)
            else:
                return
            self.salva()

    def candidati_giro(self, lista, escludi=(), artisti=None):
        """(buoni, ripiego): i brani che possono passare adesso, con il loro peso. In «ripiego» quelli di un
        artista sentito da poco (gli ultimi GIRO_ARTISTI brani prima di quel posto)."""
        g = self.stato["giro"]
        t = adesso()
        if not g.get("inizio"):
            g["inizio"] = t
        ore = max(3, int(self.regole.get("ore_senza_ripetizioni") or 0))
        if artisti is None:
            artisti = [norm((p.get("artisti") or [""])[0]) for p in self.stato["passati"][-GIRO_ARTISTI:]]
        artisti = set(a for a in artisti if a)
        uri_coda = {r.get("uri") for r in self.stato["coda"]}
        chiavi_coda = {chiave_brano(r.get("nome"), r.get("artisti")) for r in self.stato["coda"]}
        ora = self.player.get("brano") or {}
        if ora:
            uri_coda.add(ora.get("uri"))
            chiavi_coda.add(chiave_brano(ora.get("nome"), ora.get("artisti")))
        espliciti = self.regole.get("blocca_espliciti")
        lista_nera = self.regole.get("lista_nera")
        buoni, ripiego, visti = [], [], set(escludi)
        for b in lista:
            h = b["h"]
            if h in visti:
                continue
            visti.add(h)
            if b["uri"] in uri_coda or b["k"] in chiavi_coda or (espliciti and b.get("esplicito")):
                continue
            ultimo = g["suonati"].get(h, 0)
            if ultimo > t - ore * 3600:
                continue
            amati = g["amati"].get(h, 0)
            if ultimo >= g["inizio"] and not (amati >= 2 and ultimo < t - GIRO_AMATI_GIORNI * 86400):
                continue
            if self.fuori_dal_giro(h) or self.bannato(b) or (lista_nera and self.in_lista_nera(b)):
                continue
            giorni = (t - ultimo) / 86400.0 if ultimo else 30.0
            peso = (1 + 0.6 * min(amati, 5)) * (1 + min(giorni, 30.0) / 15.0) / (1 + 1.5 * g["saltati"].get(h, 0))
            (ripiego if b["an"] in artisti else buoni).append((peso, b))
        return buoni, ripiego

    def scegli_dal_giro(self, escludi=(), artisti=None):
        """Il prossimo brano della playlist principale, o None. Se il giro è finito ne comincia un altro."""
        c = self.pl_cache.get(self.principale() or "")
        lista = (c or {}).get("lista") or []
        if len(lista) < GIRO_MIN_BRANI:
            return None
        g = self.stato["giro"]
        buoni, ripiego = self.candidati_giro(lista, escludi, artisti)
        if not buoni and not ripiego and not escludi:
            vecchio = (g["inizio"], g.get("n") or 1)
            g["inizio"] = adesso()
            g["n"] = int(vecchio[1]) + 1
            buoni, ripiego = self.candidati_giro(lista)
            if buoni or ripiego:
                log.info("Giro della playlist finito: comincia il giro %d", g["n"])
                self.salva()
            else:
                g["inizio"], g["n"] = vecchio  # tutti passati da poco: per ora lascia fare a Spotify
        scelta = buoni or ripiego
        if not scelta:
            return None
        return random.choices([x[1] for x in scelta], weights=[x[0] for x in scelta])[0]

    def prepara_scaletta(self):
        """Tiene pronti i prossimi GIRO_SCALETTA brani del giro (togliendo quelli che nel frattempo non vanno più bene)."""
        c = self.pl_cache.get(self.principale() or "")
        lista = (c or {}).get("lista") or []
        if not lista:
            self.scaletta = []
            return
        ok = []
        for b in self.scaletta:
            buoni, ripiego = self.candidati_giro([b])
            if buoni or ripiego:
                ok.append(b)
        self.scaletta = ok
        while len(self.scaletta) < GIRO_SCALETTA:
            gia = {b["h"] for b in self.scaletta} | ({self.giro_inviato["h"]} if self.giro_inviato and self.giro_inviato.get("h") else set())
            # gli artisti degli ultimi GIRO_ARTISTI brani prima del posto da riempire: passati, già mandato, scaletta
            seq = [norm((p.get("artisti") or [""])[0]) for p in self.stato["passati"][-GIRO_ARTISTI:]]
            if self.giro_inviato:
                seq.append(self.giro_inviato.get("an") or "")
            seq += [x["an"] for x in self.scaletta]
            b = self.scegli_dal_giro(gia, seq[-GIRO_ARTISTI:])
            if not b:
                break
            self.scaletta.append(b)

    def invia_dal_giro(self):
        """Manda a Spotify il primo brano della scaletta del giro. True se è andato."""
        with self.lock:
            self.prepara_scaletta()
            if not self.scaletta:
                return False
            b = self.scaletta[0]
        st, d = self.sp.chiama("POST", "/me/player/queue", {"uri": b["uri"]})
        if st not in (200, 202, 204):
            raise Errore(Spotify.messaggio_errore(st, d, "Spotify non ha accettato il brano del giro"), 502)
        with self.lock:
            if self.scaletta and self.scaletta[0] is b:
                self.scaletta.pop(0)
            self.giro_inviato = b
            self.inviato_durante = (self.player.get("brano") or {}).get("uri")
            self.prossimi_letti = 0
            self.giro_errore = None
            g = self.stato["giro"]
            g["scelti"] = int(g.get("scelti") or 0) + 1
            g["ultimo"] = {"nome": b["nome"], "artisti": b["artisti"], "quando": int(adesso())}
            self.prepara_scaletta()
            self.salva()
        log.info("Dal giro della playlist: %s - %s", b["nome"], ", ".join(b["artisti"]))
        return True

    def vista_giro(self):
        with self.lock:
            g = self.stato["giro"]
            pid = self.principale()
            c = self.pl_cache.get(pid or "") or {}
            lista = c.get("lista") or []
            per_h = {}
            for b in lista:
                per_h.setdefault(b["h"], b)
            usati = sum(1 for h in per_h if g["inizio"] and g["suonati"].get(h, 0) >= g["inizio"])
            def voce(h, b=None):
                b = b or per_h.get(h) or {}
                return {"h": h, "nome": b.get("nome") or "?", "artisti": b.get("artisti") or [],
                        "saltati": g["saltati"].get(h, 0), "interi": g["interi"].get(h, 0),
                        "fuori": self.fuori_dal_giro(h), "id": b.get("id")}
            saltati = sorted((voce(h) for h in per_h if g["saltati"].get(h, 0) >= 2),
                             key=lambda x: (-(x["saltati"] / (x["saltati"] + x["interi"] + 0.5)), -x["saltati"]))[:15]
            fuori = [voce(h) for h in per_h if self.fuori_dal_giro(h)][:40]
            chiavi = c.get("chiavi") or set()
            mancanti = sorted((dict(x, h=h) for h, x in g["richiesti"].items()
                               if x.get("k") not in chiavi and x.get("n", 0) >= 2 and h not in per_h),
                              key=lambda x: (-x["n"], -x.get("ultima", 0)))[:12]
            u = g.get("ultimo")
            return {
                "attivo": bool(self.regole.get("giro_playlist", True)),
                "funziona": self.giro_attivo(),
                "contesto": self.contesto_principale,
                "letta": bool(lista), "letta_alle": ora_locale(c["quando"]) if c.get("quando") else None,
                "n": int(g.get("n") or 1),
                "inizio": time.strftime("%d/%m", time.localtime(g["inizio"])) if g.get("inizio") else None,
                "brani": len(per_h), "passati": usati, "scelti": int(g.get("scelti") or 0),
                "ultimo": {"nome": u["nome"], "artisti": u["artisti"], "ora": ora_locale(u["quando"])} if u else None,
                "scaletta": [{"nome": b["nome"], "artisti": b["artisti"]} for b in
                             ([self.giro_inviato] if self.giro_inviato else []) + self.scaletta][:6],
                "errore": self.giro_errore,
                "saltati": saltati, "fuori": fuori,
                "da_aggiungere": [{"nome": x.get("nome"), "artisti": x.get("artisti"), "n": x.get("n", 0),
                                   "link": "https://open.spotify.com/track/" + x["uri"].split(":")[-1] if x.get("uri") else None}
                                  for x in mancanti],
            }

    def azione_giro(self, nome, h):
        with self.lock:
            g = self.stato["giro"]
            if nome == "giro_ricomincia":
                g["inizio"] = adesso()
                g["n"] = int(g.get("n") or 1) + 1
                self.scaletta = []
                self.salva()
                return "Giro ricominciato: tutti i brani possono tornare (non quelli delle ultime ore)"
            if not re.fullmatch(r"[0-9a-f]{10}", h):
                raise Errore("Brano non valido")
            if nome == "giro_escludi":
                if h not in g["esclusi"]:
                    g["esclusi"].append(h)
                if h in g["riammessi"]:
                    g["riammessi"].remove(h)
                self.scaletta = [b for b in self.scaletta if b["h"] != h]
                msg = "Tolto dal giro: non passa più da solo (si può ancora chiedere)"
            else:
                if h in g["esclusi"]:
                    g["esclusi"].remove(h)
                if self.fuori_dal_giro(h) and h not in g["riammessi"]:
                    g["riammessi"].append(h)
                g["saltati"][h] = 0
                msg = "Di nuovo nel giro"
            self.salva()
            return msg

    # --- statistiche ------------------------------------------------------

    def serata(self, s=None):
        s = s or serata_di()
        tutte = self.stato["statistiche"]
        x = tutte.get(s)
        if x is None:
            x = tutte[s] = {"richieste": 0, "dal_sito": 0, "voti": 0, "passate": 0, "ritirate": 0, "tolte": 0,
                            "saltati": 0, "suonati": 0, "recensioni": 0, "rifiutate": {}, "ore": {}, "ore_telefoni": {},
                            "artisti": {}, "brani": {}, "richiedenti": [], "telefoni": [], "nuovi": 0, "ritorno": 0,
                            "prima": None, "ultima": None}
            for k in sorted(tutte)[:-400]:
                del tutte[k]
            vecchi = time.strftime("%Y-%m-%d", time.localtime(adesso() - 400 * 86400))
            self.stato["fedeli"] = {k: v for k, v in self.stato["fedeli"].items() if v[1] >= vecchi}
        return x

    def evento(self, tipo, gid=None, brano=None, sito=False, motivo=None):
        with self.lock:
            x = self.serata()
            t = time.localtime(adesso())
            if tipo == "richiesta":
                x["richieste"] += 1
                if sito:
                    x["dal_sito"] += 1
                ora = time.strftime("%H", t)
                x["ore"][ora] = x["ore"].get(ora, 0) + 1
                x["prima"] = x["prima"] or time.strftime("%H:%M", t)
                x["ultima"] = time.strftime("%H:%M", t)
                if brano:
                    art = (brano.get("artisti") or [""])[0]
                    if art and (art in x["artisti"] or len(x["artisti"]) < 300):
                        x["artisti"][art] = x["artisti"].get(art, 0) + 1
                    k = chiave_brano(brano.get("nome"), brano.get("artisti"))
                    if k in x["brani"] or len(x["brani"]) < 300:
                        b = x["brani"].setdefault(k, {"nome": brano.get("nome"), "artisti": brano.get("artisti"), "n": 0})
                        b["n"] += 1
                if gid:
                    h = impronta(gid)
                    if h not in x["richiedenti"]:
                        x["richiedenti"].append(h)
            elif tipo == "rifiutata":
                x["rifiutate"][motivo or "altro"] = x["rifiutate"].get(motivo or "altro", 0) + 1
            elif tipo in ("voto", "passata", "ritirata", "tolta", "saltato", "suonato"):
                campo = {"voto": "voti", "passata": "passate", "ritirata": "ritirate", "tolta": "tolte",
                         "saltato": "saltati", "suonato": "suonati"}[tipo]
                x[campo] += 1
            elif tipo == "recensione":
                x["recensioni"] += 1
            elif tipo in ("dedica", "dedica_rifiutata"):
                campo = "dediche" if tipo == "dedica" else "dediche_rifiutate"
                x[campo] = x.get(campo, 0) + 1
            elif tipo == "sblocco":
                x["sblocchi"] = x.get("sblocchi", 0) + 1
            elif tipo == "annuncio":
                x["annunci"] = x.get("annunci", 0) + 1
            elif tipo == "salto_premio":
                x["salti_premio"] = x.get("salti_premio", 0) + 1
            elif tipo == "bannato":
                x["bannati"] = x.get("bannati", 0) + 1
                if motivo == "ia":
                    x["bannati_ia"] = x.get("bannati_ia", 0) + 1
                tb = x.setdefault("brani_bannati", {})
                if brano:
                    k = chiave_brano(brano.get("nome"), brano.get("artisti"))
                    if k in tb or len(tb) < 300:
                        b = tb.setdefault(k, {"nome": brano.get("nome"), "artisti": brano.get("artisti"), "n": 0})
                        b["n"] += 1
            self.salva()

    def visto(self, gid):
        """Un telefono ha aperto la pagina: lo contiamo una volta per serata (nuovo o di ritorno)."""
        s = serata_di()
        if self._visti_serata[0] != s:
            self._visti_serata = (s, set())
        if gid in self._visti_serata[1]:
            return
        self._visti_serata[1].add(gid)
        with self.lock:
            x = self.serata(s)
            h = impronta(gid)
            if h in x["telefoni"]:
                return
            x["telefoni"].append(h)
            ora = time.strftime("%H", time.localtime(adesso()))
            x["ore_telefoni"][ora] = x["ore_telefoni"].get(ora, 0) + 1
            f = self.stato["fedeli"].get(h)
            if f is None:
                self.stato["fedeli"][h] = [s, s]
                x["nuovi"] += 1
            elif f[1] != s:
                x["ritorno"] += 1
                f[1] = s
            self.salva()

    def riassunto(self, s, x, top=20):
        r = {k: v for k, v in x.items() if k not in ("richiedenti", "telefoni", "artisti", "brani", "brani_bannati")}
        r["bannati"] = x.get("bannati", 0)
        r["brani_bannati"] = sorted((dict(b) for b in (x.get("brani_bannati") or {}).values()), key=lambda b: -b["n"])[:top]
        r["serata"] = s
        r["persone_richieste"] = len(x["richiedenti"])
        r["telefoni"] = len(x["telefoni"])
        r["artisti"] = sorted(([k, v] for k, v in x["artisti"].items()), key=lambda a: -a[1])[:top]
        r["brani"] = sorted((dict(b) for b in x["brani"].values()), key=lambda b: -b["n"])[:top]
        return r

    def statistiche(self, dal=None, top=20):
        with self.lock:
            tutte = self.stato["statistiche"]
            dal = dal or time.strftime("%Y-%m-%d", time.localtime(adesso() - 31 * 86400))
            return [self.riassunto(s, tutte[s], top) for s in sorted(tutte) if s >= dal]

    # --- regole dal gestionale (stato.json sul sito) ------------------------

    def leggi_remoto(self):
        url = (self.config.get("stato_sito") or STATO_SITO) + "?t=%d" % int(adesso())
        req = urllib.request.Request(url, headers={"User-Agent": "SWIG-Jukebox/" + VERSIONE, "Cache-Control": "no-cache"})
        try:
            with urllib.request.urlopen(req, timeout=12, context=self.sp.ctx) as r:
                d = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                with self.lock:
                    self.remoto.update({"letto": adesso(), "errore": None, "regole": False})
                return
            raise
        jb = (d or {}).get("jukebox") or {}
        # 1.15: orari di chiusura dal sito («orari.chiude»: 7 orari "HH:MM", 0 = domenica; solo dopo mezzanotte, prima delle 6)
        orari = (d or {}).get("orari")
        ch = orari.get("chiude") if isinstance(orari, dict) else None
        if isinstance(ch, list) and len(ch) == 7:
            nuove_ch = {}
            for g, h in enumerate(ch):
                m = re.fullmatch(r"(\d{1,2}):(\d\d)", str(h).strip())
                if m and int(m.group(1)) < 6 and int(m.group(2)) < 60:
                    nuove_ch[(g + 6) % 7] = (int(m.group(1)), int(m.group(2)))
            if len(nuove_ch) == 7 and any(CHIUSURA.get(k) != v for k, v in nuove_ch.items()):
                CHIUSURA.update(nuove_ch)
                log.info("Orari di chiusura aggiornati dal sito: %s", ", ".join(str(x) for x in ch))
        # 1.16: apertura dal sito e richieste anche fuori orario per le serate speciali
        ap = re.fullmatch(r"(\d{1,2}):(\d\d)", str((orari or {}).get("apre") or "").strip()) if isinstance(orari, dict) else None
        if ap and 12 <= int(ap.group(1)) <= 23 and int(ap.group(2)) < 60:
            APRE[:] = [int(ap.group(1)), int(ap.group(2))]
        self.fuori_orario_sito = jb.get("fuori_orario") is True
        reg = jb.get("regole")
        nuove = {k: v for k, v in reg.items() if k in REGOLE_REMOTE} if isinstance(reg, dict) else None
        if nuove and nuove != self._regole_remote:
            self.aggiorna_regole(nuove)
            self._regole_remote = nuove
            log.info("Regole aggiornate dal gestionale (%s)", d.get("aggiornato"))
        if isinstance(jb.get("playlist_richieste"), bool):
            with self.lock:
                if self.stato["playlist"].get("attiva") != jb["playlist_richieste"]:
                    self.stato["playlist"]["attiva"] = jb["playlist_richieste"]
                    self.salva()
        with self.lock:
            self.remoto = {"letto": adesso(), "aggiornato": d.get("aggiornato"), "errore": None, "regole": bool(nuove)}

    def ciclo_remoto(self):
        while not self.ferma.is_set():
            try:
                self.leggi_remoto()
            except Exception as e:
                with self.lock:
                    self.remoto["errore"] = str(e)[:160]
            if adesso() - self.agg["letto"] > 1800:
                try:
                    self.forse_aggiorna_da_solo(self.controlla_aggiornamenti())
                except Exception as e:
                    with self.lock:
                        self.agg.update({"letto": adesso(), "errore": str(e)[:160]})
            self.ferma.wait(60)

    # --- aggiornamenti dal sito (dalla 1.9) -------------------------------------

    def url_aggiornamenti(self):
        return self.config.get("aggiornamenti_sito") or AGGIORNAMENTI_SITO

    def fonte_github(self):
        return bool(self.config.get("github_token"))

    def scarica(self, url, massimo, github=False):
        h = {"User-Agent": "SWIG-Jukebox/" + VERSIONE, "Cache-Control": "no-cache"}
        if github:
            h.update({"Accept": "application/vnd.github.raw", "X-GitHub-Api-Version": "2022-11-28"})
            if self.config.get("github_token"):
                h["Authorization"] = "Bearer " + self.config["github_token"]
        req = urllib.request.Request(url, headers=h)
        with urllib.request.urlopen(req, timeout=60, context=self.sp.ctx) as r:
            dati = r.read(massimo + 1)
        if len(dati) > massimo:
            raise Errore("Il file scaricato è troppo grande")
        return dati

    def controlla_aggiornamenti(self):
        """Legge jukebox/versione.json da GitHub (con la chiave, dalla 1.20) o dal sito. Restituisce la versione nuova,
        o None se questa è l'ultima."""
        gh = self.fonte_github()
        try:
            if gh:
                d = json.loads(self.scarica(GITHUB_API % (GITHUB_REPO, "jukebox/versione.json"), 65536, True).decode("utf-8"))
            else:
                d = json.loads(self.scarica(self.url_aggiornamenti() + "?t=%d" % int(adesso()), 65536).decode("utf-8"))
        except urllib.error.HTTPError as e:
            if gh and e.code in (401, 403):
                raise Errore("GitHub non accetta la chiave: controlla che sia giusta e non scaduta")
            if e.code != 404:
                raise
            d = {}
        disp = None
        if isinstance(d, dict) and versione_tupla(d.get("versione")) > versione_tupla(VERSIONE):
            f, h = str(d.get("file") or ""), str(d.get("sha256") or "").lower()
            if re.match(r"^jukebox/[A-Za-z0-9._-]+$", f) and re.match(r"^[0-9a-f]{64}$", h):
                disp = {"versione": str(d["versione"])[:12], "file": f, "sha256": h,
                        "note": str(d.get("note") or "")[:600], "data": str(d.get("data") or "")[:20],
                        "fonte": "github" if gh else "sito"}
        with self.lock:
            self.agg.update({"letto": adesso(), "disponibile": disp, "errore": None, "fonte": "github" if gh else "sito"})
        if disp:
            log.info("Aggiornamento disponibile: %s", disp["versione"])
        return disp

    @staticmethod
    def estrai_pacchetto(dati, dest):
        """Estrae il tar.gz in dest/swig-jukebox controllando ogni voce (niente percorsi strani, link o file di dati)."""
        try:
            tar = tarfile.open(fileobj=io.BytesIO(dati), mode="r:gz")
        except (tarfile.TarError, OSError):
            raise Errore("Il pacchetto non si apre")
        with tar:
            membri = tar.getmembers()
            if not membri or len(membri) > 500:
                raise Errore("Pacchetto non valido")
            for m in membri:
                parti = m.name.split("/")
                if (m.name.startswith("/") or ".." in parti or parti[0] != "swig-jukebox" or not (m.isfile() or m.isdir())
                        or (len(parti) > 1 and parti[1] in NOMI_DATI)):
                    raise Errore("Pacchetto non valido: " + m.name[:80])
            for m in membri:
                if hasattr(tarfile, "data_filter"):
                    tar.extract(m, dest, filter="data")
                else:
                    tar.extract(m, dest)
        sorgente = os.path.join(dest, "swig-jukebox")
        if not os.path.isfile(os.path.join(sorgente, "jukebox.py")):
            raise Errore("Nel pacchetto manca il programma")
        return sorgente

    @staticmethod
    def prova_importazione(sorgente):
        """Carica il programma nuovo in un processo a parte (senza avviarlo): se ha errori, non si installa."""
        codice = ("import importlib.util, sys\n"
                  "s = importlib.util.spec_from_file_location('jukebox_nuovo', sys.argv[1])\n"
                  "m = importlib.util.module_from_spec(s)\n"
                  "s.loader.exec_module(m)\n"
                  "print(m.VERSIONE)")
        tmp = tempfile.mkdtemp(prefix="swig-prova-")
        try:
            env = dict(os.environ, SWIG_JUKEBOX_DATA=tmp)
            r = subprocess.run([sys.executable, "-c", codice, os.path.join(sorgente, "jukebox.py")], env=env, cwd=tmp,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if r.returncode != 0:
            ultima = ([x for x in r.stderr.strip().splitlines() if x.strip()] or ["errore sconosciuto"])[-1]
            raise Errore("La versione nuova ha un errore e non la installo: " + ultima[:200])
        return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else None

    def aggiorna_programma(self):
        with self.lock:
            if self.agg["in_corso"]:
                raise Errore("C'è già un aggiornamento in corso", 409)
            self.agg["in_corso"] = True
        try:
            disp = self.controlla_aggiornamenti()
            if not disp:
                raise Errore("Hai già l'ultima versione (%s)" % VERSIONE)
            if disp.get("fonte") == "github":
                dati = self.scarica(GITHUB_API % (GITHUB_REPO, disp["file"]), PACCHETTO_MAX * 2, True)
            else:
                base = self.url_aggiornamenti().rsplit("/jukebox/", 1)[0]
                dati = self.scarica(base + "/" + disp["file"], PACCHETTO_MAX * 2)
            if disp["file"].endswith(".txt"):
                try:
                    dati = base64.b64decode(b"".join(dati.split()), validate=True)
                except ValueError:
                    raise Errore("Il pacchetto scaricato non è integro: riprova tra poco")
            if hashlib.sha256(dati).hexdigest() != disp["sha256"]:
                raise Errore("Il pacchetto scaricato non è integro: riprova tra poco")
            nuovo = os.path.join(CARTELLA_AGG, "nuovo")
            shutil.rmtree(nuovo, ignore_errors=True)
            os.makedirs(nuovo)
            sorgente = self.estrai_pacchetto(dati, nuovo)
            if versione_del_file(os.path.join(sorgente, "jukebox.py")) != disp["versione"]:
                raise Errore("Il pacchetto non contiene la versione %s" % disp["versione"])
            self.prova_importazione(sorgente)
            return self.installa(sorgente, disp["versione"])
        except Exception:
            with self.lock:
                self.agg["in_corso"] = False
            raise

    def versione_precedente(self):
        p = os.path.join(CARTELLA_AGG, "precedente")
        try:
            with open(os.path.join(p, "VERSIONE.txt"), encoding="utf-8") as f:
                v = f.read().strip()
        except OSError:
            return None
        return v if v and v != VERSIONE and os.path.isfile(os.path.join(p, "jukebox.py")) else None

    def ripristina_programma(self):
        """Torna alla versione di prima (che a sua volta resta come «precedente»: si può tornare avanti)."""
        v = self.versione_precedente()
        if not v:
            raise Errore("Non c'è una versione di prima da rimettere")
        with self.lock:
            if self.agg["in_corso"]:
                raise Errore("C'è già un aggiornamento in corso", 409)
            self.agg["in_corso"] = True
        try:
            nuovo = os.path.join(CARTELLA_AGG, "nuovo")
            shutil.rmtree(nuovo, ignore_errors=True)
            sorgente = os.path.join(nuovo, "swig-jukebox")
            shutil.copytree(os.path.join(CARTELLA_AGG, "precedente"), sorgente)
            os.remove(os.path.join(sorgente, "VERSIONE.txt"))
            self.prova_importazione(sorgente)
            return self.installa(sorgente, v)
        except Exception:
            with self.lock:
                self.agg["in_corso"] = False
            raise

    def installa(self, sorgente, versione):
        """Copia della versione attuale in aggiornamento/precedente, file nuovi al loro posto, guardiano, riavvio."""
        os.makedirs(CARTELLA_AGG, exist_ok=True)
        prec = os.path.join(CARTELLA_AGG, "precedente")
        prossima = prec + ".tmp"
        shutil.rmtree(prossima, ignore_errors=True)
        os.makedirs(prossima)
        voci = sorted(set(os.listdir(sorgente)) | {"jukebox.py", "static"})
        for n in voci:
            if n not in NOMI_DATI and os.path.exists(os.path.join(APP_DIR, n)):
                copia_voce(os.path.join(APP_DIR, n), os.path.join(prossima, n))
        with open(os.path.join(prossima, "VERSIONE.txt"), "w", encoding="utf-8") as f:
            f.write(VERSIONE)
        shutil.rmtree(prec, ignore_errors=True)
        os.replace(prossima, prec)
        nuovi = [n for n in os.listdir(sorgente) if not os.path.exists(os.path.join(APP_DIR, n))]
        scrivi_json(os.path.join(CARTELLA_AGG, "in_corso.json"), {"da": VERSIONE, "a": versione, "quando": adesso(), "nuovi": nuovi})
        for n in os.listdir(sorgente):
            unisci_voce(os.path.join(sorgente, n), os.path.join(APP_DIR, n))
        for n in ("jukebox.py", "jukebox.sh"):
            if os.path.exists(os.path.join(APP_DIR, n)):
                os.chmod(os.path.join(APP_DIR, n), 0o755)
        g = os.path.join(CARTELLA_AGG, "guardiano.py")
        with open(g, "w", encoding="utf-8") as f:
            f.write(GUARDIANO)
        porta = int(os.environ.get("SWIG_PORTA") or self.config["porta"])
        with open(os.path.join(CARTELLA_AGG, "guardiano.log"), "a") as uscita:
            subprocess.Popen([sys.executable, g, APP_DIR, DATA_DIR, str(porta), versione, str(os.getpid())],
                             stdin=subprocess.DEVNULL, stdout=uscita, stderr=subprocess.STDOUT,
                             close_fds=True, start_new_session=True)
        log.info("Installata la %s al posto della %s: riavvio", versione, VERSIONE)
        self.evento("aggiornamento")
        threading.Timer(1.5, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
        return "Installata la %s: il jukebox si riavvia e torna tra circa 20 secondi. La musica non si ferma." % versione

    def esito_aggiornamento(self):
        """All'avvio: com'è andato l'ultimo aggiornamento (per la gestione)."""
        info = leggi_json(os.path.join(CARTELLA_AGG, "in_corso.json"))
        if info and info.get("a") == VERSIONE:
            # il guardiano non ha fatto in tempo a scriverlo (per esempio il Mac si è spento): è partita, quindi è andato
            try:
                scrivi_json(os.path.join(CARTELLA_AGG, "esito.json"), {"ok": True, "da": info.get("da"), "a": VERSIONE, "quando": adesso()})
            except OSError:
                pass
        return leggi_json(os.path.join(CARTELLA_AGG, "esito.json"))

    def forse_aggiorna_da_solo(self, disp):
        """1.20: con la chiave di GitHub, di mattina (7-16) e senza musica installa da solo la versione nuova; una
        versione che è già partita male una volta (esito.json) non si riprova da sola: resta il tasto «Aggiorna»."""
        if not disp or disp.get("fonte") != "github" or self.config.get("agg_automatico") is False:
            return False
        if not (ORE_AGG_AUTO[0] <= time.localtime().tm_hour < ORE_AGG_AUTO[1]):
            return False
        with self.lock:
            if self.player.get("suona") or self.agg.get("in_corso"):
                return False
        es = leggi_json(os.path.join(CARTELLA_AGG, "esito.json")) or {}
        if str(es.get("a")) == disp["versione"] and not es.get("ok"):
            return False
        log.info("Aggiornamento automatico alla %s (da GitHub)", disp["versione"])
        self.aggiorna_programma()
        return True

    def vista_aggiornamento(self):
        es = leggi_json(os.path.join(CARTELLA_AGG, "esito.json")) or self.agg_esito
        with self.lock:
            a = dict(self.agg)
        a["versione"] = VERSIONE
        a["letto"] = ora_locale(a["letto"]) if a["letto"] else None
        a["precedente"] = self.versione_precedente()
        a["github"] = self.fonte_github()
        a["ore_auto"] = "%d-%d" % ORE_AGG_AUTO
        if es and adesso() - float(es.get("quando") or 0) < 24 * 3600:
            a["esito"] = dict(es, ora=time.strftime("%d/%m %H:%M", time.localtime(float(es.get("quando") or 0))))
        else:
            a["esito"] = None
        return a

    def ciclo_spotify(self):
        while not self.ferma.is_set():
            try:
                if self.volume_da_rimettere is not None and adesso() >= self.sp.fermo_fino:
                    v = self.volume_da_rimettere
                    if self.rimetti_volume(v):
                        log.info("Volume rimesso a %s dopo il blocco di Spotify", v)
                attesa = self.giro()
                if self.calmo():
                    attesa = max(attesa, 6)
            except Errore as e:
                with self.lock:
                    self.player["errore"] = e.messaggio
                log.warning("Spotify: %s", e.messaggio)
                attesa = max(10, self.sp.fermo_fino - adesso())
            except Exception:
                log.exception("Errore nel ciclo Spotify")
                attesa = 15
            self.sveglia.wait(attesa)
            self.sveglia.clear()


JB = None  # istanza globale, creata in main()


# --------------------------------------------------------------------------
# Server web
# --------------------------------------------------------------------------

PAGINE = {
    "/": "ospiti.html",
    "/gestione": "gestione.html",
    "/schermo": "schermo.html",
    "/cartello": "cartello.html",
    "/pronto": "pronto.html",
}

TIPI = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".webmanifest": "application/manifest+json",
}

CSP = ("default-src 'self'; img-src 'self' data: https://*.scdn.co https://*.spotifycdn.com; "
       "style-src 'self' 'unsafe-inline'; font-src 'self'; "
       "script-src 'self' 'unsafe-inline'; connect-src 'self'; media-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
       "form-action 'self'")


def pagina_semplice(titolo, testo, link=None):
    extra = '<p><a href="%s">%s</a></p>' % link if link else ""
    return ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>%s</title><body style='font:17px/1.5 -apple-system,system-ui,sans-serif;background:#120f26;"
            "color:#eeeaff;padding:32px;max-width:560px;margin:auto'><h1 style='font-size:24px'>%s</h1><p>%s</p>%s"
            % (titolo, titolo, testo, extra))


class Gestore(BaseHTTPRequestHandler):
    server_version = "SwigJukebox/" + VERSIONE
    sys_version = ""

    def log_message(self, formato, *args):
        log.debug("%s %s", self.address_string(), formato % args)

    # --- risposte ----------------------------------------------------------

    def _invia(self, codice, corpo, tipo, intestazioni=None):
        if isinstance(corpo, str):
            corpo = corpo.encode("utf-8")
        self.send_response(codice)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        intestazioni = dict(intestazioni or {})
        self.send_header("Cache-Control", intestazioni.pop("Cache-Control", "no-store"))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        for k, v in self.intestazioni_sito().items():
            self.send_header(k, v)
        for c in getattr(self, "_cookie", []):
            self.send_header("Set-Cookie", c)
        for k, v in intestazioni.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corpo)

    def json(self, dati, codice=200):
        self._invia(codice, json.dumps(dati, ensure_ascii=False), "application/json; charset=utf-8")

    def errore(self, e):
        d = {"errore": e.messaggio}
        d.update(e.extra)
        self.json(d, e.codice)

    def html(self, testo, codice=200):
        self._invia(codice, testo, "text/html; charset=utf-8")

    def vai(self, dove):
        self._invia(302, b"", "text/plain", {"Location": dove})

    # --- cookie --------------------------------------------------------------

    def cookie(self, nome):
        try:
            c = SimpleCookie(self.headers.get("Cookie") or "")
            return c[nome].value if nome in c else None
        except Exception:
            return None

    def origine_sito(self):
        """L'origine del sito se la richiesta arriva da swigbar.net (o da un'origine di prova in config)."""
        o = (self.headers.get("Origin") or "").rstrip("/")
        ammesse = set(ORIGINI_SITO) | set(JB.config.get("origini_sito") or [])
        return o if o and o in ammesse else None

    def intestazioni_sito(self):
        o = self.origine_sito()
        percorso = urllib.parse.urlparse(self.path).path.rstrip("/")
        if not o or percorso not in API_PER_IL_SITO:
            return {}
        return {"Access-Control-Allow-Origin": o, "Vary": "Origin",
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type, X-Swig-Ospite",
                "Access-Control-Max-Age": "600"}

    def do_OPTIONS(self):
        if self.intestazioni_sito():
            return self._invia(204, b"", "text/plain")
        self._invia(403, b"", "text/plain")

    def ospite(self):
        # dal sito il cliente si presenta con un codice tenuto nel suo telefono (i cookie tra siti diversi
        # Safari li blocca); dalla pagina del jukebox vale il cookie
        # (dalla 1.7 anche nell'indirizzo, ?o=...: così le letture del sito non hanno bisogno
        # della richiesta preliminare del browser e arrivano prima)
        h = self.headers.get("X-Swig-Ospite") or ""
        if not h:
            h = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("o") or [""])[0]
        if self.origine_sito() and re.match(r"^[A-Za-z0-9_-]{16,40}$", h):
            return h
        gid = self.cookie("swig_g")
        if gid and re.match(r"^[A-Za-z0-9_-]{16,40}$", gid):
            return gid
        gid = secrets.token_urlsafe(16)
        self._cookie = getattr(self, "_cookie", []) + [
            "swig_g=%s; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly" % gid]
        return gid

    def gestore_ok(self):
        return JB.sessione_valida(self.cookie("swig_a"))

    def apri_sessione(self):
        """Il browser del Mac del jukebox entra in gestione senza codice."""
        self._cookie = getattr(self, "_cookie", []) + [
            "swig_a=%s; Path=/; Max-Age=%d; SameSite=Lax; HttpOnly" % (JB.nuova_sessione(), 60 * 24 * 3600)]

    def locale(self):
        """Vero solo per chi usa il browser del Mac del locale (non per chi arriva da internet)."""
        if self.headers.get("X-Forwarded-For") or self.headers.get("Tailscale-Funnel-Request"):
            return False
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost") and self.client_address[0] in ("127.0.0.1", "::1")

    def corpo_json(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n > 16384:
            raise Errore("Richiesta troppo grande", 413)
        raw = self.rfile.read(n) if n else b""
        if not raw:
            return {}
        try:
            d = json.loads(raw.decode("utf-8"))
        except Exception:
            raise Errore("Richiesta non valida")
        if not isinstance(d, dict):
            raise Errore("Richiesta non valida")
        return d

    def stesso_sito(self):
        """Blocca le richieste POST che arrivano da altri siti."""
        origine = self.headers.get("Origin")
        if not origine:
            return True
        da = urllib.parse.urlparse(origine).netloc.lower()
        ammessi = {(self.headers.get("Host") or "").lower(),
                   (self.headers.get("X-Forwarded-Host") or "").lower(),
                   urllib.parse.urlparse(JB.config.get("indirizzo_pubblico") or "").netloc.lower()}
        ammessi.discard("")
        if da and da in ammessi:
            return True
        if self.origine_sito() and urllib.parse.urlparse(self.path).path.rstrip("/") in API_PER_IL_SITO:
            return True
        return da.split(":")[0] in ("127.0.0.1", "localhost")

    # --- GET -----------------------------------------------------------------

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            self._get()
        except Errore as e:
            self.errore(e)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            log.exception("Errore su GET %s", self.path)
            try:
                self.errore(Errore("Errore interno", 500))
            except Exception:
                pass

    def _get(self):
        url = urllib.parse.urlparse(self.path)
        percorso = url.path.rstrip("/") or "/"
        q = urllib.parse.parse_qs(url.query)

        if percorso in PAGINE:
            if percorso == "/":
                self.ospite()
            return self.file_statico(PAGINE[percorso])
        if percorso.startswith("/static/"):
            return self.file_statico(percorso[len("/static/"):])
        if percorso == "/salute":
            return self.json({"ok": True, "versione": VERSIONE, "collegato": JB.collegato()})
        if percorso == "/api/stato":
            return self.json(JB.vista_pubblica(self.ospite()))
        if percorso == "/api/schermo":
            return self.json(JB.vista_pubblica(None))
        if percorso == "/api/chat":
            try:
                dopo = int((q.get("dopo") or ["0"])[0])
            except ValueError:
                dopo = 0
            return self.json(JB.chat.vista(self.ospite(), None, dopo))
        if percorso == "/api/dj":
            h = self.headers.get("X-Swig-Ospite") or (q.get("o") or [""])[0]
            return self.json(JB.vista_dj(self.ospite() if h or self.cookie("swig_g") else None))
        if percorso == "/api/cerca":
            gid = self.ospite()
            try:
                da = int((q.get("da") or ["0"])[0] or 0)
            except ValueError:
                da = 0
            ris = JB.cerca(gid, (q.get("q") or [""])[0], da)
            return self.json({"risultati": ris, "da": da, "altri": len(ris) >= RISULTATI_PAGINA and da + RISULTATI_PAGINA < RISULTATI_MAX})
        if percorso == "/api/statistiche":
            codice = re.sub(r"[^A-Z0-9]", "", (self.headers.get("X-Swig-Codice") or "").upper())
            atteso = re.sub(r"[^A-Z0-9]", "", (JB.config.get("codice_gestione") or "").upper())
            if not (self.gestore_ok() or (codice and atteso and secrets.compare_digest(codice, atteso))):
                raise Errore("Serve il codice di gestione", 401)
            dal = (q.get("dal") or [""])[0]
            dal = dal if re.match(r"^\d{4}-\d{2}-\d{2}$", dal) else None
            return self.json({"versione": VERSIONE, "serate": JB.statistiche(dal)})
        if percorso == "/api/gestione/stato":
            if not self.gestore_ok():
                raise Errore("Serve il codice di gestione", 401)
            return self.json(JB.vista_gestione())
        if percorso == "/api/gestione/annuncio.wav":
            if not self.gestore_ok():
                raise Errore("Serve il codice di gestione", 401)
            intro = (q.get("intro") or [""])[0]
            file, _ = JB.genera_annuncio((q.get("testo") or [""])[0], {"sigla": True, "stacco": "corta", "niente": False}.get(intro),
                                         (q.get("voce") or [""])[0] or None)
            with open(file, "rb") as f:
                return self._invia(200, f.read(), "audio/wav")
        if percorso.startswith("/api/gestione/jingle/"):
            if not self.gestore_ok():
                raise Errore("Serve il codice di gestione", 401)
            f = JB.file_jingle(urllib.parse.unquote(percorso[len("/api/gestione/jingle/"):]))
            with open(f, "rb") as x:
                return self._invia(200, x.read(), JINGLE_EST.get(os.path.splitext(f)[1].lower(), "application/octet-stream"))
        if percorso == "/gestione/collega":
            if not self.locale():
                return self.html(pagina_semplice(
                    "Fallo dal Mac del locale",
                    "Spotify si collega solo dal Mac dove gira il jukebox. Sul Mac del locale apri "
                    "<b>http://127.0.0.1:%d/gestione</b>, entra con il codice e premi Collega Spotify."
                    % int(JB.config["porta"])), 400)
            if not self.gestore_ok():
                self.apri_sessione()
            return self.vai(JB.inizia_oauth())
        if percorso == "/callback":
            if q.get("error"):
                return self.html(pagina_semplice(
                    "Collegamento annullato",
                    "Spotify dice: %s." % re.sub(r"[^\w .-]", "", q["error"][0]),
                    ("/gestione", "Torna alla gestione")), 400)
            try:
                dopo = JB.concludi_oauth((q.get("code") or [""])[0], (q.get("state") or [""])[0])
            except Errore as e:
                return self.html(pagina_semplice("Collegamento non riuscito",
                                                 re.sub(r"[<>&]", "", e.messaggio),
                                                 ("/gestione", "Torna alla gestione")), 400)
            return self.vai(dopo)
        if percorso == "/benvenuto":
            # aperta dall'installatore: il browser del Mac entra in gestione e collega Spotify da solo
            if not self.locale():
                return self.vai("/")
            if not self.gestore_ok():
                self.apri_sessione()
            if (not JB.collegato() or JB.serve_ricollegare()) and JB.config.get("client_id"):
                return self.vai(JB.inizia_oauth("/pronto"))
            return self.vai("/pronto")
        if percorso == "/api/pronto":
            if not self.locale():
                raise Errore("Solo dal Mac del jukebox", 403)
            v = JB.vista_pubblica(None)
            c = JB.config.get("codice_gestione") or ""
            return self.json({
                "versione": VERSIONE, "collegato": JB.collegato(), "client_id": bool(JB.config.get("client_id")),
                "ricollega": JB.serve_ricollegare(),
                "suona": bool((v.get("adesso") or {}).get("suona")), "aperto": v.get("aperto"),
                "indirizzo": JB.config.get("indirizzo_pubblico") or "", "codice": c[:4] + "-" + c[4:],
            })
        if percorso == "/favicon.ico":
            return self.file_statico("icona.svg")
        self.html(pagina_semplice("Pagina inesistente", "Qui non c'è niente.", ("/", "Vai al jukebox")), 404)

    def file_statico(self, nome):
        nome = os.path.basename(nome)
        est = os.path.splitext(nome)[1].lower()
        percorso = os.path.join(STATIC_DIR, nome)
        if est not in TIPI or not os.path.isfile(percorso):
            raise Errore("File non trovato", 404)
        with open(percorso, "rb") as f:
            dati = f.read()
        cache = "no-cache" if est == ".html" else "public, max-age=86400"
        self._invia(200, dati, TIPI[est], {"Cache-Control": cache})

    # --- POST ----------------------------------------------------------------

    def do_POST(self):
        try:
            if not self.stesso_sito():
                raise Errore("Richiesta da un altro sito", 403)
            self._post()
        except Errore as e:
            self.errore(e)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            log.exception("Errore su POST %s", self.path)
            try:
                self.errore(Errore("Errore interno", 500))
            except Exception:
                pass

    def _post(self):
        percorso = urllib.parse.urlparse(self.path).path.rstrip("/")
        if percorso == "/api/gestione/jingle":
            if not self.gestore_ok():
                raise Errore("Serve il codice di gestione", 401)
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0 or n > JINGLE_MAX:
                raise Errore("Il file è vuoto o più grande di 15 MB", 413)
            nome = urllib.parse.unquote(self.headers.get("X-Nome-File") or "")
            dati = self.rfile.read(n)
            return self.json({"messaggio": JB.salva_jingle(nome, dati), "radio": JB.vista_radio()})
        d = self.corpo_json()

        if percorso == "/api/richiedi":
            gid, tid = self.ospite(), str(d.get("id") or "")
            membro = JB.iscritto(d.get("conto"))
            try:
                ris = JB.richiedi(gid, tid, str(d.get("nome") or ""), str(d.get("dedica") or ""), membro)
            except Errore as e:
                JB.evento("rifiutata", motivo=motivo_rifiuto(e))
                raise
            if ris.get("messaggio") == "Aggiunto in coda":
                JB.evento("richiesta", gid, JB.cache_brani.get(tid), sito=bool(self.origine_sito()))
                JB.chat.evento_coda(gid, JB.cache_brani.get(tid))
            else:
                JB.evento("voto")
            return self.json(ris)
        if percorso == "/api/premio":
            gid = self.ospite()
            msg = JB.usa_premio(gid, str(d.get("premio") or ""), str(d.get("richiesta") or "") or None, JB.iscritto(d.get("conto")))
            return self.json({"messaggio": msg, "dj": JB.io_dj(gid)})
        if percorso == "/api/nome":
            gid = self.ospite()
            return self.json({"nome": JB.imposta_nome_dj(gid, str(d.get("nome") or "")), "dj": JB.io_dj(gid)})
        if percorso == "/api/vota":
            ris = JB.vota(self.ospite(), str(d.get("richiesta") or ""), str(d.get("verso") or "su"), JB.iscritto(d.get("conto")))
            if ris.get("votato"):
                JB.evento("voto")
            return self.json(ris)
        if percorso == "/api/io":
            # 1.21: il sito si presenta (con il token di chi è entrato con Google): il jukebox calcola il livello
            gid = self.ospite()
            JB.livello(gid, JB.iscritto(d.get("conto")))
            return self.json(JB.vista_pubblica(gid))
        # 1.22: Chat Live
        if percorso == "/api/chat":
            gid = self.ospite()
            try:
                dopo = int(d.get("dopo") or 0)
            except (TypeError, ValueError):
                dopo = 0
            return self.json(JB.chat.vista(gid, JB.iscritto(d.get("conto")), dopo))
        if percorso == "/api/chat/scrivi":
            gid = self.ospite()
            return self.json(JB.chat.scrivi(gid, JB.iscritto(d.get("conto")), str(d.get("testo") or ""), str(d.get("nome") or "")))
        if percorso == "/api/chat/rapido":
            gid = self.ospite()
            return self.json(JB.chat.rapido_invia(gid, JB.iscritto(d.get("conto")), str(d.get("k") or ""), str(d.get("nome") or "")))
        if percorso == "/api/chat/presenza":
            gid = self.ospite()
            return self.json(JB.chat.presenza(gid, JB.iscritto(d.get("conto")), d.get("lat"), d.get("lon"), d.get("acc")))
        if percorso == "/api/chat/staff":
            gid = self.ospite()
            return self.json(JB.chat.staff(gid, d.get("conto"), str(d.get("azione") or "vedi"), d.get("id"), d.get("lat"), d.get("lon")))
        if percorso == "/api/ritira":
            ris = JB.ritira(self.ospite(), str(d.get("richiesta") or ""))
            JB.evento("ritirata")
            return self.json(ris)
        if percorso == "/api/evento":
            if str(d.get("tipo") or "") == "recensione":
                gid = self.ospite()
                with JB.lock:
                    chiave = (serata_di(), "rec", gid)
                    gia = chiave in JB.visti
                    JB.visti[chiave] = adesso()
                if not gia:
                    JB.evento("recensione")
            return self.json({"ok": True})
        if percorso == "/api/gestione/entra":
            sessione = JB.entra(str(d.get("codice") or ""))
            self._cookie = ["swig_a=%s; Path=/; Max-Age=%d; SameSite=Strict; HttpOnly"
                            % (sessione, 60 * 24 * 3600)]
            return self.json({"ok": True})
        if percorso == "/api/gestione/esci":
            JB.esci(self.cookie("swig_a"))
            self._cookie = ["swig_a=; Path=/; Max-Age=0; SameSite=Strict; HttpOnly"]
            return self.json({"ok": True})

        if not self.gestore_ok():
            raise Errore("Serve il codice di gestione", 401)
        if percorso == "/api/gestione/azione":
            return self.json({"messaggio": JB.azione(str(d.get("azione") or ""), d.get("richiesta"))})
        if percorso == "/api/gestione/regole":
            return self.json({"messaggio": JB.aggiorna_regole(d)})
        if percorso == "/api/gestione/playlist":
            return self.json({"messaggio": JB.imposta_playlist(d)})
        if percorso == "/api/gestione/voce_scarica":
            return self.json({"messaggio": JB.scarica_voce(str(d.get("voce") or "")), "radio": JB.vista_radio()})
        if percorso == "/api/gestione/voce_togli":
            return self.json({"messaggio": JB.togli_voce(str(d.get("voce") or "")), "radio": JB.vista_radio()})
        if percorso == "/api/gestione/jingle_togli":
            return self.json({"messaggio": JB.togli_jingle(str(d.get("nome") or "")), "radio": JB.vista_radio()})
        if percorso == "/api/gestione/annuncio":
            return self.json({"messaggio": JB.annuncia(str(d.get("testo") or ""))})
        if percorso == "/api/gestione/scollega":
            JB.scollega()
            return self.json({"messaggio": "Spotify scollegato"})
        raise Errore("Indirizzo sconosciuto", 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64


def prepara_log():
    os.makedirs(DATA_DIR, exist_ok=True)
    gestore = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=1000000, backupCount=2, encoding="utf-8")
    gestore.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%d/%m %H:%M:%S"))
    log.addHandler(gestore)
    if os.environ.get("SWIG_LOG_TERMINALE"):
        log.addHandler(logging.StreamHandler(sys.stderr))
    log.setLevel(logging.DEBUG if os.environ.get("SWIG_DEBUG") else logging.INFO)


def main():
    global JB
    prepara_log()
    JB = Jukebox()
    porta = int(os.environ.get("SWIG_PORTA") or JB.config["porta"])
    host = JB.config.get("ascolta") or "127.0.0.1"
    server = Server((host, porta), Gestore)
    log.info("SWIG Jukebox %s in ascolto su http://%s:%d", VERSIONE, host, porta)
    try:
        with open(PID_PATH, "w") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass

    def chiudi(*_):
        log.info("Chiusura")
        JB.ferma.set()
        JB.sveglia.set()
        JB.pl_sveglia.set()
        JB.ban_sveglia.set()
        JB.annunci_sveglia.set()
        JB.aperture_sveglia.set()
        JB.scrivi_se_serve()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, chiudi)
    signal.signal(signal.SIGINT, chiudi)
    threading.Thread(target=JB.ciclo_spotify, name="spotify", daemon=True).start()
    threading.Thread(target=JB.ciclo_playlist, name="playlist", daemon=True).start()
    threading.Thread(target=JB.ciclo_bannati, name="bannati", daemon=True).start()
    threading.Thread(target=JB.ciclo_remoto, name="remoto", daemon=True).start()
    threading.Thread(target=JB.ciclo_annunci, name="annunci", daemon=True).start()
    threading.Thread(target=JB.ciclo_aperture, name="aperture", daemon=True).start()
    threading.Thread(target=JB.prepara_radio, name="radio", daemon=True).start()
    threading.Thread(target=JB.ciclo_salvataggio, name="salvataggio", daemon=True).start()
    threading.Thread(target=JB.chat.ciclo, name="chat", daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        JB.ferma.set()
        JB.sporco = True
        JB.scrivi_se_serve()


if __name__ == "__main__":
    main()
