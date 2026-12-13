"""Traducerea (RO -> EN) a mesajelor serverului. Limba vine din antetul X-Lang trimis de pagină."""
from __future__ import annotations

import contextvars
import re

lang_var: contextvars.ContextVar[str] = contextvars.ContextVar("lang", default="ro")

EXACT = {
    "Dată invalidă": "Invalid date",
    "Data nu poate fi în viitor": "The date cannot be in the future",
    "Index invalid": "Invalid index",
    "Indexul e mai mic decât citirea dinainte. Dacă ai schimbat contorul, bifează „contor nou”.": "The index is lower than the previous reading. If you replaced the meter, tick “new meter”.",
    "Indexul e mai mare decât citirea de după această dată": "The index is higher than the reading after this date",
    "Citire inexistentă": "Reading not found",
    "Valoare în afara limitelor": "Value out of range",
    "Doar administratorul poate face asta": "Only the administrator can do that",
    "Niciun termostat adăugat": "No thermostat added",
    "Termostat inexistent": "Thermostat not found",
    "Parola curentă este greșită": "The current password is wrong",
    "Email invalid": "Invalid email",
    "Există deja un utilizator cu acest email": "A user with this email already exists",
    "Utilizator inexistent": "User not found",
    "Nu te poți șterge pe tine": "You cannot delete yourself",
    "Trebuie să rămână cel puțin un administrator": "At least one administrator must remain",
    "Completează emailul și parola contului Salus": "Enter the Salus account email and password",
    "Cont Salus inexistent": "Salus account not found",
    "Alege cel puțin un dispozitiv": "Choose at least one device",
    "Numele nu poate fi gol": "The name cannot be empty",
    "Parola Salus salvată nu poate fi citită. Introdu din nou emailul și parola.": "The saved Salus password cannot be read. Enter the email and password again.",
    "Parola Salus salvată nu poate fi citită (SECRET_KEY schimbat?). Șterge și adaugă din nou termostatul.": "The saved Salus password cannot be read (SECRET_KEY changed?). Delete and add the thermostat again.",
    "Neautentificat": "Not authenticated",
    "Botul Telegram nu este configurat. Administratorul trebuie să pună tokenul botului.": "The Telegram bot is not configured. The administrator must set the bot token.",
    "Nicio conversație Telegram legată": "No Telegram chat is linked",
    "Conversație inexistentă": "Chat not found",
    "Setează puterea calorifică (kWh/mc) din factură, la Setări.": "Set the calorific value (kWh/m³) from your invoice in Settings.",
    "Adaugă cel puțin un tarif (preț în lei/MWh) la Setări factură.": "Add at least one tariff (price in lei/MWh) in the invoice settings.",
    "Perioadă invalidă": "Invalid period",
    "Nu am consum pentru această perioadă. Treci indexurile contorului de la începutul și sfârșitul ei.": "No consumption for this period. Enter the meter readings from its start and end.",
    "Două tarife au aceeași dată de început": "Two tariffs have the same start date",
    "Completează cel puțin o temperatură": "Enter at least one temperature",
    "Înregistrare inexistentă": "Entry not found",
    "Lipsește 'mode' sau 'on'": "Missing 'mode' or 'on'",
    "Programul nu poate fi editat în siguranță": "The schedule cannot be edited safely",
    "Nu există o copie salvată": "No saved backup exists",
    "Copia salvată e coruptă": "The saved backup is corrupt",
    "Interval invalid": "Invalid interval",
    "Coordonate invalide": "Invalid coordinates",
    "Prea multe puncte pentru granularitatea aleasă: alege o granularitate mai mare sau un interval mai scurt.":
        "Too many points for the chosen granularity: pick a coarser granularity or a shorter interval.",
    "Nu am găsit niciun dispozitiv în contul Salus": "No device found in the Salus account",
    "Mod necunoscut": "Unknown mode",
    "Boost: 1, 2 sau 3 ore": "Boost: 1, 2 or 3 hours",
    "Calibrarea: între -3 și +3 °C": "Calibration: between -3 and +3 °C",
    "Histerezis: valoare necunoscută": "Hysteresis: unknown value",
    "Punct invalid (ora HH:MM și temperatura)": "Invalid point (time HH:MM and temperature)",
    "Nu știu cum marchează termostatul punctele nefolosite; folosește exact 6 puncte pe zi":
        "I don't know how the thermostat marks unused points; use exactly 6 points per day",
    "citire 32/32: sesiune stricată": "32/32 reading: broken session",
}
DAYS = {"Luni": "Monday", "Marți": "Tuesday", "Miercuri": "Wednesday", "Joi": "Thursday", "Vineri": "Friday",
        "Sâmbătă": "Saturday", "Duminică": "Sunday"}
PATTERNS = [
    (r"Parola trebuie să aibă cel puțin (\d+) caractere", r"The password must have at least \1 characters"),
    (r"Granularitate necunoscută: (.*)", r"Unknown granularity: \1"),
    (r"(.*) \(nu mai încerc login încă (\d+) s, ca să nu blochez contul\)", r"\1 (not retrying login for \2 s, to avoid locking the account)"),
    (r"Salus a respins login-ul \(HTTP (\d+)\)(.*)", r"Salus rejected the login (HTTP \1)\2"),
    (r"Nu pot contacta Salus: (.*)", r"Cannot reach Salus: \1"),
    (r"Salus indisponibil \(HTTP (\d+)\)", r"Salus unavailable (HTTP \1)"),
    (r"Niciun dispozitiv din cont nu expune temperatura camerei\. Dispozitive: (.*)", r"No device in the account exposes the room temperature. Devices: \1"),
    (r"Nu pot citi datele de la Salus: (.*)", r"Cannot read data from Salus: \1"),
    (r"Scrierea către Salus a eșuat: (.*)", r"Writing to Salus failed: \1"),
    (r"Temperatura trebuie să fie între ([\d.,]+) și ([\d.,]+) °C, în pași de 0,5 \(ai dat ([\d.,]+)\)", r"Temperature must be between \1 and \2 °C in 0.5 steps (you gave \3)"),
    (r"Temperatura trebuie să fie între ([\d.,]+) și ([\d.,]+) °C", r"Temperature must be between \1 and \2 °C"),
    (r"Temperatura trebuie să fie între ([\d.,]+) și ([\d.,]+)", r"Temperature must be between \1 and \2"),
    (r"O zi are între 1 și (\d+) puncte", r"A day has between 1 and \1 points"),
    (r"Oră invalidă: (.*)", r"Invalid time: \1"),
    (r"Două puncte la aceeași oră: (.*)", r"Two points at the same time: \1"),
    (r"Termostatul nu raportează programul \(lipsesc (.*)\)\. Vezi panoul de diagnostic\.", r"The thermostat does not report the schedule (missing \1). See the diagnostics panel."),
    (r"Format necunoscut pentru: (.*)\. Nu scriu nimic\.", r"Unknown format for: \1. I am not writing anything."),
    (r"Nu pot reproduce exact programul din (.*) \(format neașteptat\)\. Nu scriu nimic, ca să nu stric programul\.",
     r"I cannot reproduce the \1 schedule exactly (unexpected format). I am not writing anything, to avoid breaking the schedule."),
    (r"Căutarea locației a eșuat: (.*)", r"Location search failed: \1"),
    (r"Nu pot obține meteo de la Open-Meteo: (.*)", r"Cannot get weather from Open-Meteo: \1"),
    (r"Istoricul meteo nu a putut fi obținut: (.*)", r"Weather history could not be fetched: \1"),
]
_COMPILED = [(re.compile(p + r"$", re.S), r) for p, r in PATTERNS]


def tr(msg):
    """Traduce `msg` în limba cererii curente (RO rămâne neschimbat)."""
    if not isinstance(msg, str) or lang_var.get() != "en":
        return msg
    if msg in EXACT:
        return EXACT[msg]
    for rx, rep in _COMPILED:
        if rx.match(msg):
            out = rx.sub(rep, msg)
            break
    else:
        return msg
    for ro, en in DAYS.items():
        out = out.replace(ro, en)
    return out
