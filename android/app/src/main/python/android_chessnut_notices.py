"""Translate Android Chessnut BLE notices using PicoChess's selected language."""
from time import monotonic

from configobj import ConfigObj, ConfigObjError


# Keep the board name recognizable and avoid machine-local Android wording at the clock.
_MESSAGES = {
    "en": ("Searching for Chessnut", "Connecting to Chessnut", "Chessnut: reading position",
           "Choose a Chessnut board", "Chessnut: Bluetooth is off", "Chessnut: Bluetooth permission missing",
           "Chessnut: retrying connection", "Chessnut not connected"),
    "de": ("Suche nach Chessnut", "Verbinde mit Chessnut", "Chessnut: lese Brettstellung",
           "Chessnut-Brett auswählen", "Chessnut: Bluetooth ist aus", "Chessnut: Bluetooth-Berechtigung fehlt",
           "Chessnut: neue Verbindung", "Chessnut nicht verbunden"),
    "fr": ("Recherche Chessnut", "Connexion à Chessnut", "Chessnut : lecture du plateau",
           "Choisir un plateau Chessnut", "Chessnut : Bluetooth désactivé", "Chessnut : autorisation Bluetooth manquante",
           "Chessnut : reconnexion", "Chessnut non connecté"),
    "it": ("Ricerca Chessnut", "Connessione a Chessnut", "Chessnut: lettura posizione",
           "Scegli una scacchiera Chessnut", "Chessnut: Bluetooth spento", "Chessnut: permesso Bluetooth mancante",
           "Chessnut: riconnessione", "Chessnut non connesso"),
    "es": ("Buscando Chessnut", "Conectando a Chessnut", "Chessnut: leyendo la posición",
           "Elige un tablero Chessnut", "Chessnut: Bluetooth desactivado", "Chessnut: falta permiso de Bluetooth",
           "Chessnut: reconectando", "Chessnut no conectado"),
    "nl": ("Zoeken naar Chessnut", "Verbinden met Chessnut", "Chessnut: leest de stelling",
           "Kies een Chessnut-bord", "Chessnut: Bluetooth staat uit", "Chessnut: Bluetooth-toestemming ontbreekt",
           "Chessnut: opnieuw verbinden", "Chessnut niet verbonden"),
}


def localize_chessnut_notice(row, language):
    if row.get("enabled") is not True:
        return row
    mode = row.get("mode")
    if mode not in ("search", "connect", "error"):
        return row
    detail = str(row.get("detail", "")).casefold()
    notice = row.get("notice")
    if notice == "bluetooth-off" or ("bluetooth" in detail and ("ausgeschaltet" in detail or " is off" in detail)):
        index = 4
    elif notice == "retrying" or any(word in detail for word in ("erneut mit", "wiederverbindungs", "retry", "reconnect")):
        index = 6
    elif "berechtigung" in detail or "permission" in detail:
        index = 5
    elif mode == "search":
        index = 3 if any(word in detail for word in ("wählen", "choose")) else 0
    elif mode == "connect":
        index = 2 if "lese brettstellung" in detail or "reading position" in detail else 1
    else:
        index = 7
    text = _MESSAGES.get(language, _MESSAGES["en"])[index]
    device = " ".join(str(row.get("device") or "").split())[:60]
    if index == 6 and device:
        text = text.replace("Chessnut", device, 1)
    return dict(row, detail=text, clock_animated=index in (0, 1, 2, 6))


class ChessnutClockLocale:
    def __init__(self, path):
        self._path = path
        self._language = "en"
        self._checked_until = 0.0

    def __call__(self, row):
        if row.get("enabled") is not True or row.get("mode") not in ("search", "connect", "error"):
            return row
        now = monotonic()
        if now >= self._checked_until:
            self._checked_until = now + 1.0
            try:
                self._language = str(ConfigObj(str(self._path), encoding="utf-8").get("language", "en")).lower()
            except (OSError, ValueError, ConfigObjError):
                pass
        return localize_chessnut_notice(row, self._language)
