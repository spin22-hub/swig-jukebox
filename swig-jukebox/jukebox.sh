#!/bin/bash
# SWIG Jukebox - comandi da Terminale sul Mac del locale.
# Uso: bash ~/Library/Application\ Support/SwigJukebox/jukebox.sh <comando>

DIR="$HOME/Library/Application Support/SwigJukebox"
CONFIG="$DIR/config.json"
PLIST="$HOME/Library/LaunchAgents/bar.swig.jukebox.plist"
ETICHETTA="bar.swig.jukebox"
PY=/usr/bin/python3
COMANDO="bash ~/Library/Application\\ Support/SwigJukebox/jukebox.sh"

cfg_get() {
  "$PY" - "$CONFIG" "$1" <<'EOF'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    d = {}
v = d.get(sys.argv[2], "")
print("" if v is None else v)
EOF
}

cfg_set() {
  "$PY" - "$CONFIG" "$1" "$2" <<'EOF'
import json, os, sys
p, k, v = sys.argv[1:4]
try:
    d = json.load(open(p))
except Exception:
    d = {}
d[k] = int(v) if k == "porta" else v
t = p + ".tmp"
with open(t, "w") as f:
    json.dump(d, f, ensure_ascii=False, indent=1)
os.replace(t, p)
EOF
}

PORTA="$(cfg_get porta)"; [ -z "$PORTA" ] && PORTA=8765

trova_tailscale() {
  local c
  for c in "$(command -v tailscale 2>/dev/null)" \
           /Applications/Tailscale.app/Contents/MacOS/Tailscale \
           /opt/homebrew/bin/tailscale /usr/local/bin/tailscale; do
    if [ -n "$c" ] && [ -x "$c" ]; then echo "$c"; return 0; fi
  done
  return 1
}

acceso() { launchctl print "gui/$UID/$ETICHETTA" >/dev/null 2>&1; }

avvia() {
  if acceso; then
    launchctl kickstart -k "gui/$UID/$ETICHETTA"
  else
    launchctl bootstrap "gui/$UID" "$PLIST"
  fi
  local i
  for i in $(seq 1 30); do
    curl -fs "http://127.0.0.1:$PORTA/salute" >/dev/null 2>&1 && return 0
    sleep 0.5
  done
  echo "Il jukebox non risponde. Ultime righe dell'avvio:"
  tail -n 15 "$DIR/avvio.log" 2>/dev/null
  return 1
}

codice_leggibile() {
  local c; c="$(cfg_get codice_gestione)"
  echo "${c:0:4}-${c:4}"
}

case "${1:-}" in
  stato)
    if acceso && curl -fs "http://127.0.0.1:$PORTA/salute" >/dev/null 2>&1; then
      echo "Il jukebox è acceso."
      curl -fs "http://127.0.0.1:$PORTA/salute" | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print("Spotify collegato." if d.get("collegato") else "Spotify NON collegato: apri la gestione e premi Collega Spotify.")'
    else
      echo "Il jukebox è spento. Per accenderlo: $COMANDO avvia"
    fi
    IND="$(cfg_get indirizzo_pubblico)"
    echo "Gestione sul Mac:  http://127.0.0.1:$PORTA/gestione"
    if [ -n "$IND" ]; then
      echo "Indirizzo per i clienti:  $IND"
      echo "Gestione da telefono:     $IND/gestione"
    else
      echo "Indirizzo per i clienti: non ancora impostato ($COMANDO pubblica)"
    fi
    echo "Codice di gestione: $(codice_leggibile)"
    echo
    echo "Ultime righe del registro:"
    tail -n 8 "$DIR/jukebox.log" 2>/dev/null
    ;;
  avvia)
    avvia && echo "Jukebox acceso."
    ;;
  riavvia)
    avvia && echo "Jukebox riavviato."
    ;;
  ferma)
    launchctl bootout "gui/$UID/$ETICHETTA" 2>/dev/null
    echo "Jukebox fermato. Si riaccende da solo al prossimo riavvio del Mac, oppure con: $COMANDO avvia"
    ;;
  registro)
    tail -n 60 "$DIR/jukebox.log" 2>/dev/null
    ;;
  codice)
    echo "Codice di gestione: $(codice_leggibile)"
    ;;
  gestione)
    open "http://127.0.0.1:$PORTA/gestione"
    ;;
  schermo)
    open "http://127.0.0.1:$PORTA/schermo"
    ;;
  cartello)
    open "http://127.0.0.1:$PORTA/cartello"
    ;;
  pronto)
    open "http://127.0.0.1:$PORTA/benvenuto"
    ;;
  pubblica)
    TS="$(trova_tailscale)" || {
      echo "Tailscale non è installato su questo Mac."
      echo "1. Scaricalo da https://tailscale.com/download/mac (oppure dal Mac App Store) e installalo."
      echo "2. Aprilo e fai l'accesso (va bene un account Google o Apple)."
      echo "3. Rilancia: $COMANDO pubblica"
      exit 1
    }
    if ! "$TS" status >/dev/null 2>&1; then
      echo "Tailscale è installato ma non è collegato: apri l'app Tailscale, fai l'accesso e rilancia questo comando."
      exit 1
    fi
    echo "Metto il jukebox su internet con Tailscale Funnel (accesso pubblico)."
    LOGF="$(mktemp)"
    "$TS" funnel --bg "$PORTA" >"$LOGF" 2>&1 &
    PID=$!
    APERTO=""
    for i in $(seq 1 900); do
      kill -0 "$PID" 2>/dev/null || break
      if [ -z "$APERTO" ]; then
        URL="$(grep -Eo 'https://login\.tailscale\.com/[^[:space:]]+' "$LOGF" | head -n 1)"
        if [ -n "$URL" ]; then
          open "$URL"; APERTO=1
          echo "Si è aperta una pagina di Tailscale: conferma l'attivazione di Funnel. Aspetto qui, poi continuo da solo."
        fi
      fi
      sleep 1
    done
    if kill -0 "$PID" 2>/dev/null; then kill "$PID" 2>/dev/null; echo "Tailscale non ha risposto in tempo."; RC=1; else wait "$PID"; RC=$?; fi
    grep -v '^[[:space:]]*$' "$LOGF" | tail -n 6; rm -f "$LOGF"
    if [ "$RC" != 0 ]; then
      echo
      echo "Funnel non si è attivato. Controlla nella console di Tailscale (login.tailscale.com) che"
      echo "HTTPS e Funnel siano abilitati, poi rilancia: $COMANDO pubblica"
      exit 1
    fi
    DNS="$("$TS" status --json | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null)"
    if [ -z "$DNS" ]; then
      echo "Funnel è attivo, ma non riesco a leggere l'indirizzo: inseriscilo a mano nella gestione (Regole > Indirizzo pubblico)."
      exit 1
    fi
    cfg_set indirizzo_pubblico "https://$DNS"
    avvia >/dev/null
    echo
    echo "Fatto. Indirizzo per i clienti: https://$DNS"
    echo "Il primo collegamento può metterci qualche minuto ad attivarsi."
    ;;
  nascondi)
    TS="$(trova_tailscale)" && { "$TS" funnel --https=443 off 2>/dev/null || "$TS" funnel reset 2>/dev/null; }
    echo "Il jukebox non è più raggiungibile da internet (sul Mac continua a funzionare)."
    ;;
  disinstalla)
    read -r -p "Tolgo il jukebox da questo Mac? Scrivi si per confermare: " R
    [ "$R" = "si" ] || [ "$R" = "sì" ] || { echo "Annullato."; exit 0; }
    TS="$(trova_tailscale)" && { "$TS" funnel --https=443 off 2>/dev/null || "$TS" funnel reset 2>/dev/null; }
    launchctl bootout "gui/$UID/$ETICHETTA" 2>/dev/null
    rm -f "$PLIST"
    DEST="$HOME/Desktop/SwigJukebox-rimosso-$(date +%Y%m%d-%H%M)"
    mv "$DIR" "$DEST"
    echo "Jukebox tolto. I suoi file (impostazioni e registro) sono sulla Scrivania in $(basename "$DEST"): puoi cestinarli."
    ;;
  *)
    echo "SWIG Jukebox - comandi:"
    echo "  stato        com'è messo, indirizzi e codice di gestione"
    echo "  gestione     apre la pagina di gestione"
    echo "  schermo      apre lo schermo con il QR"
    echo "  cartello     apre il cartellino da stampare"
    echo "  pubblica     mette il jukebox su internet con Tailscale (per i telefoni dei clienti)"
    echo "  nascondi     toglie il jukebox da internet"
    echo "  riavvia      riavvia il jukebox"
    echo "  ferma        lo ferma fino al prossimo riavvio del Mac"
    echo "  registro     ultime righe del registro"
    echo "  codice       mostra il codice di gestione"
    echo "  disinstalla  toglie tutto"
    echo
    echo "Esempio: $COMANDO stato"
    ;;
esac
