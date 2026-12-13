# Salus Plus

> 🇬🇧 English documentation: [README.md](README.md). Acesta este README-ul în limba română (cel complet la zi cu aplicația).

Dashboard self-hosted pentru termostatul **Salus iT500 / iT500 Plus**: control, istoric pe ani, grafice și meteo exterior.

Folosește același backend cloud ca aplicația mobilă Salus (Arrayent). Portalul web `salus-it500.com` a fost oprit în octombrie 2026, deci nu mai e folosit deloc.

> API-ul Salus este neoficial și nedocumentat. Poate fi schimbat oricând de Salus. Proiectul nu este afiliat cu Salus Controls.

## Program orar și histerezis

**Program orar.** Programul stă în termostat, în atributele `A00`–`A06` (luni–duminică), ca text de până la 6 puncte × 4 caractere (oră, minut, grade, zecimi, fiecare caracter = `ord(c) − 48`). Formatul vine din integrările comunitare, iar termostatul tău nu a fost testat de mine.

Siguranța la scriere:
1. Aplicația învață din programul citit de la termostat cum sunt marcate punctele nefolosite.
2. Editarea se activează **doar dacă re-codificarea programului curent reproduce exact valorile citite**. Altfel vezi un mesaj cu motivul și aplicația nu scrie nimic.
3. Înainte de fiecare salvare se păstrează o copie (cea dinainte de ultima salvare și originalul de la prima salvare), cu restaurare din „Copii de siguranță".
4. Se scrie câte o zi pe apel, iar termostatul trebuie să raporteze înapoi valoarea nouă ca să apară „confirmat".

Un punct = moment de comutare: de la ora aleasă se ține temperatura până la următorul punct; înainte de primul punct rămâne temperatura ultimului punct din ziua precedentă. O zi are între 1 și 6 puncte.

**Histerezis (S15).** Atributul S15 nu e o temperatură, ci un **cod** ales din lista termostatului, la fel ca în aplicația mobilă. Opțiunile din dashboard:

| Opțiune | Cod S15 | Verificat pe termostat |
|---|---|---|
| ± 0,25 °C | 1 | da |
| ± 0,5 °C | 0 | da |
| ± 1 °C | 2 | da |
| ± 1,5 °C | 3 | da |
| ± 2 °C | 4 | **nu** (dedus din șir; dacă nu merge, vezi mai jos) |
| TPI, 6 cicluri on/off pe oră | 134 | da |
| TPI, 9 cicluri on/off pe oră | 137 | da |

Valoarea mai mică înseamnă temperatură mai stabilă, dar centrala pornește și oprește mai des. TPI reglează prin cicluri fixe pe oră, nu prin prag. Un cod necunoscut apare ca „Cod necunoscut N" și nu se pierde. Dacă ± 2 °C nu e confirmat de termostat, alege-l din aplicația mobilă, citește valoarea din **Date brute** și corectează codul în `HYSTERESIS_CODES` (`app/salus_client.py`) și `HYST` (`static/app.js`).

## Grafice

Fiecare grafic are controale proprii, salvate în browser:
- **Interval:** 24 ore (pe zile, cu ◀ ▶), 7 zile, 10 zile, 30 zile, 3 luni, 1 an, 2 ani, 5 ani sau **Personalizat** (de la – până la).
- **Granularitate:** Auto, 15 min, 1 oră, 6 ore, 1 zi, 1 săptămână, 1 lună (lista diferă puțin de la un grafic la altul).
- **Durata funcționării centralei** se calculează din ciclurile pornire → oprire, nu din medii de citiri. La trecerea cu cursorul vezi, de exemplu, „a funcționat 54 min din 1h00min (91%) · 1 pornire". Pe găleți foarte fine (sub 15 min) vezi „pornită" / „oprită".
- Duratele se afișează în minute până la o oră, apoi ca `1h05min`.
- **Exterior:** ultimele ~10 zile vin din prognoza Open-Meteo, iar restul din arhiva lor (`archive-api.open-meteo.com`, valori de reanaliză). Pentru intervale peste 60 de zile se folosește media zilnică.

## Reîmprospătare automată

| Ce | Cât de des | Cum |
|---|---|---|
| Citirea de la Salus (server) | `POLL_SECONDS`, implicit 120 s | colectorul din container; salvează în istoric |
| Starea din pagină (temperatură, mod, indicatori) | 30 s | pagina cere starea de la server, nu de la Salus |
| Graficele | 120 s | doar dacă intervalul nu e „Personalizat" și nu te uiți la o zi din trecut |
| Meteo exterior | 30 min | pagina și serverul (cache de 30 min); „Schimbă locația" reîncarcă imediat |
| Ceasul | 5 s | local, în browser |

Pagina nu se reîncarcă singură; se actualizează doar datele. Reîmprospătarea din pagină nu consumă baterie. Doar „Trezește termostatul" și comenzile îl trezesc.

## Limbă (RO / EN)

În antetul paginii (și pe pagina de login) sunt butoanele **RO | EN**. Româna e limba implicită; alegerea se păstrează în browser (`localStorage`, cheia `lang`) și se aplică după o reîncărcare automată. Se traduc tot interfața, graficele, descrierile meteo și mesajele de eroare ale serverului (browserul trimite antetul `X-Lang`, iar `app/i18n.py` traduce mesajele). Textele englezești sunt în `static/i18n.js` (cheia = textul românesc). Dacă adaugi un text nou în interfață, îl pui în `T('…')` și în dicționarul `EN`. Numele locației meteo vine de la Open-Meteo și nu e tradus.

## Mai mulți utilizatori și mai multe termostate

Aplicația poate fi pusă pe un server și folosită de mai multe persoane. Fiecare utilizator web își vede **doar propriile termostate**, cu istoricul, graficele, programul și locația meteo ale lor. Nici administratorul nu vede datele altora în interfață.

- **Administrator.** Primul utilizator (cel din configurația veche) e administrator. Din cardul **Cont și termostate** → **Utilizatori** poate crea utilizatori, reseta parolele lor, da sau scoate dreptul de admin și șterge utilizatori. Nu există înregistrare liberă: conturile le creează doar adminul. Trebuie să rămână mereu cel puțin un admin.
- **Termostate.** Un utilizator poate avea oricâte termostate, din unul sau mai multe conturi Salus. În **Cont și termostate** → **Adaugă termostat** introduci emailul și parola contului Salus, apeși **Caută dispozitive**, bifezi termostatele (gateway-ul nu apare) și le dai un nume. Pentru încă un termostat din același cont Salus alegi contul din listă, fără să mai tastezi parola. Cu două sau mai multe termostate apare un selector în antet.
- **Admin pentru altcineva.** Adminul poate adăuga termostate în contul altui utilizator (câmpul „Pentru utilizatorul"), tastând contul Salus al acestuia.
- **Parolele Salus** se salvează în baza de date, **criptate** (AES, cheia derivată din `secret_key`). Fără `secrets/secret_key` baza de date singură nu le dezvăluie. Dacă schimbi `secret_key`, parolele Salus salvate nu mai pot fi citite și trebuie adăugate din nou (termostatele afișează o eroare).
- **Ștergere.** Ștergerea unui termostat șterge și istoricul lui. Când dispare ultimul termostat al unui cont Salus, se șterge și parola criptată a contului.
- **Fiecare termostat** are propriul login Salus și propria buclă de citire. Cu multe termostate din același cont, ține `POLL_SECONDS` mare (120 sau mai mult).

### Parola uitată (dashboard)

| Cine | Cum se resetează |
|---|---|
| Utilizator obișnuit | Îi spui adminului. Adminul intră în **Cont și termostate** → **Utilizatori**, scrie o parolă nouă în dreptul lui și apasă **Resetează parola**. Sesiunile lui vechi se închid. |
| Administrator | Din server, direct pe baza de date. Fără email și fără SMTP: |

```bash
docker compose exec salus-plus python -m app.admin reset-password EMAIL
```

Comanda cere parola nouă de două ori (nu se afișează). Dacă aplicația nu rulează: `docker compose run --rm salus-plus python -m app.admin reset-password EMAIL`. Alte comenzi: `list-users`, `create-admin EMAIL`. Parola minimă are 8 caractere. Fiecare utilizator își poate schimba singur parola din **Cont și termostate** → **Schimbă parola mea**.

### Trecerea de la versiunea cu un singur utilizator

Nu trebuie făcut nimic special: rulezi `docker compose up -d --build`. La prima pornire aplicația creează adminul din `APP_USER` / `app_password_hash` (sau emailul Salus, dacă `APP_USER` lipsește), creează termostatul din `salus_user` / `salus_pass` și mută pe el tot istoricul, locația și copiile programului. Tabelele vechi rămân în baza de date ca `legacy_readings` și `legacy_cycles` (copie de siguranță; le poți șterge mai târziu). După prima pornire fișierele `salus_user`, `salus_pass`, `app_password_hash` și `SALUS_DEVICE_ID` nu mai sunt folosite. Parola de administrator se mai schimbă doar cu comanda de mai sus.

## Aranjarea cardurilor

Butonul **✎** din antet pornește modul de aranjare. Fiecare card primește o bară cu:
- **▲ ▼**: mută cardul mai sus sau mai jos (printre cele vizibile);
- **🙈**: ascunde cardul. Cardurile ascunse apar la sfârșit, în lista **Ascunse**, cu butonul **Arată**. Cardul **Cont și termostate** nu se poate ascunde. Ascunderea e doar vizuală: alertele Telegram și istoricul merg mai departe. Dacă ascunzi cardul de gaz, dispare și avertismentul „treci indexul" din antet;
- **▁**: minimizează cardul la o bară cu titlul. În afara modului de aranjare apeși pe bară ca să-l deschizi sau să-l minimizezi la loc (cardurile care se deschid deja singure, precum Program orar, Cont, Telegram și diagnosticul, nu au butonul);
- **◧**: jumătate de lățime. Pe ecran lat (peste 960 px) două carduri „jumătate" stau alăturate, iar pagina se lărgește. Pe telefon nu are efect;
- **S / M / L**: înălțimea graficelor din card.

**Gata** închide modul de aranjare, iar **Resetează aranjarea** readuce ordinea implicită. Aranjarea e salvată pe contul fiecărui utilizator (în `user_prefs`), deci arată la fel pe telefon și pe calculator. API: `GET/POST/DELETE /api/layout`.

## Bot Telegram

Poți controla termostatul și din Telegram: stare, temperatură, mod, boost, indexul de gaz, presetări rapide (butoane) și alerte. Botul rulează în același container, nu deschide niciun port și e **oprit** cât timp nu ai pus tokenul.

**Activare (o singură dată, administratorul):**

1. În Telegram deschide **@BotFather** → `/newbot`, alege un nume și un username și copiază tokenul.
2. Pune tokenul în fișierul de secret (nu îl lipi în chat și nu-l pune în `docker-compose.yml`):

```bash
read -r -s -p "Token bot: " t; printf '%s' "$t" > secrets/telegram_token; unset t; chmod 600 secrets/telegram_token
docker compose up -d --build
```

La o instalare mai veche fișierul nu există și `docker compose` dă eroare. Creează-l întâi gol: `install -m 600 /dev/null secrets/telegram_token`. Fișier gol = fără bot.

**Legarea unui cont (fiecare utilizator, pentru contul lui):**

1. În dashboard: **Telegram** → **Generează cod de legare** (cod valabil 10 minute, de unică folosință).
2. Trimite botului `/leaga ABCD-EFGH`. Mesajul cu codul este șters automat din conversație.
3. Poți lega până la 5 conversații la același cont (de exemplu tu și partenerul). Le deconectezi din același card sau cu `/deslegare`.

**Comenzi** (în română sau engleză, după limba paginii când ai generat codul):

| Comandă | Ce face |
|---|---|
| `/status` | starea termostatului activ, cu butoane: presetări, −0,5/+0,5, mod, boost, actualizare |
| `/set 21.5` | setează temperatura (5–34,5 °C) |
| `/preseturi` | butoane cu presetările (Confort / Eco / Absent… sau ale tale) |
| `/mod program\|manual\|vara\|iarna` | schimbă modul; fără argument arată butoane |
| `/boost 2`, `/boost 2 24`, `/boost off` | încălzire forțată 1–3 h (opțional cu temperatură) sau anulare |
| `/gaz 1234.567` | trece indexul de azi (`/gaz 1234.5 nou` după schimbarea contorului); fără argument arată ultima citire |
| `/factura` | factura estimată de gaz pe ultima perioadă (după ziua de facturare) |
| `/centrala tur 55 apa 48` | notează temperaturile setate pe centrală; fără argument arată ultimele valori |
| `/alerte` | pornește/oprește alertele (butoane); `/alerte frig 15`, `/alerte frig off` |
| `/termostat` | alege termostatul activ dacă ai mai multe |
| `/ajutor`, `/deslegare` | ajutor, deconectare |

**Presetările** se definesc în dashboard, la **Telegram** → *Presetări rapide* (până la 6 per termostat, nume + temperatură).

**Alerte** (personale: fiecare utilizator le pornește, le oprește și le reglează din dashboard sau din bot):

| Alertă | Implicit | Se trimite când |
|---|---|---|
| Frig | pornită, 16 °C | temperatura din cameră scade sub prag (revine „ok" la prag + 0,5 °C) |
| Cald | oprită, 26 °C | temperatura din cameră depășește pragul |
| Fără date | pornită, 30 min | termostatul nu a mai raportat de atâta timp (și un mesaj când datele revin) |
| Baterie slabă | pornită | termostatul raportează baterii slabe |
| Centrala cere căldură continuu | oprită, 6 h | termostatul cere căldură fără pauză de atâtea ore (indiciu de problemă) |
| Memento index gaz | oprită, 7 zile | de la ultimul index trecut au trecut atâtea zile (reamintire săptămânală) |

Fiecare alertă se trimite o singură dată când apare și o dată când se rezolvă, nu la fiecare citire. Alertele nu se evaluează în primele 2 minute după pornire, ca termostatele să apuce să citească.

**Dacă `/status` nu răspunde:** în `docker compose logs salus-plus` caută liniile `salus-plus.telegram`. Mesajele pe care Telegram le refuză (de exemplu din cauza formatării) sunt retrimise automat ca text simplu. Un token greșit sau revocat apare ca `getMe: 401`.

**Securitate:**
- Botul răspunde **doar** conversațiilor private legate de un cont (lista albă). Grupurile sunt ignorate, iar o conversație nelegată primește doar instrucțiunile de legare.
- Codul de legare e păstrat doar ca hash, expiră în 10 minute și se consumă la prima folosire. După 5 coduri greșite de la aceeași conversație (sau 30 în total) legarea se blochează 15 minute.
- Tokenul e un Docker secret și nu apare în loguri. Dacă a ajuns undeva unde nu trebuia, revocă-l la @BotFather (`/revoke`) și pune unul nou.
- Un utilizator poate comanda doar termostatele propriului cont; butoanele din mesaje sunt verificate pe server la fiecare apăsare.
- Mesajele din Telegram trec prin serverele Telegram (nu sunt criptate end-to-end pentru boți). Nu conțin parole, doar temperaturi, moduri și indexuri.

## Centrală: temperaturi setate (notate manual)

Termostatul iT500 și centrala fără modul wifi nu expun temperatura de tur sau a apei calde, deci aplicația **nu le poate citi sau schimba**. Cardul **Centrală: temperaturi setate** este un jurnal: notezi ce ai setat tu pe centrală (tur calorifere și apă caldă, în °C) și vezi ultima valoare și istoricul. Se salvează doar câmpurile modificate față de ultima notare. Limite: tur 20–85 °C, apă caldă 30–70 °C.

Din Telegram: `/centrala` arată ultimele valori, `/centrala tur 55 apa 48` (sau doar una dintre ele, sau `/centrala 55 48`) le notează. Datele sunt per termostat, în `boiler_settings` din `salus.db`, și se șterg odată cu termostatul.

## Consum de gaz (contor, index introdus manual)

Cardul **Consum gaz (contor)** (sub ciclurile centralei) calculează consumul din indexul contorului pe care îl treci tu. Fiecare termostat (casă) are contorul și istoricul lui.

- **Adaugă index:** alegi data citirii și scrii indexul din contor, în mc. Consumul apare după a doua citire. Dacă citești indexul în zile diferite, aplicația repartizează consumul între două citiri în mod egal pe zilele dintre ele. În grafic, barele estimate (medie între două citiri) sunt mai deschise la culoare. Zilele de după ultima citire rămân goale: nu se extrapolează nimic.
- **Afișat:** graficul pe ultimele 30 de zile, totalul de mc și media pe zi (doar pe zilele cu date), costul și energia (dacă ai completat prețul și puterea calorifică din factură).
- **mc pe grad-zi:** consumul împărțit la gradele-zi din aceeași perioadă (cât de frig a fost afară, din Open-Meteo, față de un prag implicit de 15 °C, care se poate schimba în setări). Îți arată consumul independent de vreme: poți compara ierni diferite sau efectul unei setări de temperatură.
- **Încălzire vs apă caldă și gătit:** estimare din toate intervalele dintre citiri (consum = a·zile + b·ore în care termostatul a cerut căldură). Apare după cel puțin 3 intervale și 14 zile cu termostatul conectat, și devine mai bună cu cât ai mai multe citiri. E o estimare, nu o măsurătoare.
- **Luna aceasta:** consumul de până acum și estimarea la final de lună, din media zilelor cu date.
- **Memento:** dacă ultimul index e mai vechi de 7 zile, apare un mesaj sub antet (apasă-l ca să ajungi la card).
- **Validare:** un index mai mic decât cel dinainte e refuzat, ca să prinzi greșelile de tastare. Dacă ai schimbat contorul, bifează **contor nou / resetat**: consumul nu se calculează între ultima citire veche și aceasta. Poți șterge o citire din **Citiri salvate și setări**.

**Consum în funcție de temperatura de afară.** Sub graficul zilnic apare un grafic cu un punct pe fiecare interval între două citiri (consumul mediu pe zi față de temperatura medie de afară în acele zile, ultimele ~180 de zile; punctele mai mari sunt intervale mai lungi). Dreapta de tendință, calculată după cel puțin 3 intervale cu temperaturi diferite, spune cât consumi fără încălzire (apă caldă și gătit, peste pragul de grade-zile) și cât adaugă fiecare grad mai rece, cu exemple la 0 °C și 10 °C. Temperaturile vin din Open-Meteo; fără ele graficul nu apare.

**Factură estimată.** Cardul de gaz calculează factura în felul furnizorului, ca să știi suma înainte să vină factura. Pentru fiecare zi a perioadei ia consumul (mc, din indexurile tale), îl transformă în kWh cu puterea calorifică (PCS) și grupează zilele pe perioadele de preț. Fiecare linie se rotunjește ca pe factură: cantitatea la 3 zecimale, prețul la 5, valorile la 2.

Cele două butoane de salvare („Salvează setările" și „Salvează setările factură") salvează **împreună** tot: prețul, PCS-ul, gradele-zi, TVA-ul, ziua de facturare și tarifele. „+ Adaugă tarif" și 🗑 păstrează ce ai scris deja în câmpuri.

După fiecare salvare a setărilor (consum sau factură), secțiunea rămâne deschisă și apare confirmarea „Setări salvate." chiar sub butoane; valorile rămân în câmpuri la redeschidere.

Ce completezi, o singură dată, din factura ta (**Citiri salvate și setări**):
- **Puterea calorifică (kWh/mc)**, „Pcs" de pe factură. Se schimbă puțin de la o lună la alta; pune valoarea ultimei facturi.
- **TVA (%)** și **Ziua de facturare** (1–28). Cu ele aplicația găsește singură ultima perioadă încheiată. Dacă ai trecut un index la cel mult 3 zile de ziua așteptată, perioada începe și se termină la acel index, ca pe factură (furnizorii nu sunt exacți la zi). Perioada se poate schimba oricând din câmpurile **De la / Până la**.
- **Tarifele**, din secțiunea „Calcul preț" a facturii, în lei/MWh fără TVA, cu data de la care se aplică: **prețul contractual** (preț gaz + distribuție + transport) și, dacă apare, **prețul plafonat** (de ex. conform OUG). Factura folosește cel mai mic dintre cele două. Când furnizorul schimbă prețul, adaugi un tarif nou cu data lui.

Precizia depinde de indexuri: factura e exactă dacă ai trecut indexul în ziua de facturare (sau cu o zi înainte/după). Pentru zilele fără citire ulterioară aplicația completează cu media zilelor cunoscute și marchează rezultatul ca **estimare**. Nu sunt incluse taxe fixe lunare, accize sau regularizări: dacă furnizorul tău are așa ceva pe factură, diferența apare la verificare. Verificat pe o factură reală (două perioade de preț): toate sumele de pe linii ies la bani.

În Telegram, `/factura` trimite factura estimată pe ultima perioadă.

Datele sunt stocate în `gas_readings` din `salus.db` și se șterg odată cu termostatul. Fac parte din copia de siguranță a lui `./data`.

## Cuprins

0. [Mai mulți utilizatori și termostate](#mai-mulți-utilizatori-și-mai-multe-termostate)
0. [Aranjarea cardurilor](#aranjarea-cardurilor)
0. [Bot Telegram](#bot-telegram)
0. [Centrală: temperaturi setate](#centrală-temperaturi-setate-notate-manual)
0. [Consum de gaz](#consum-de-gaz-contor-index-introdus-manual)
1. [Funcții](#funcții)
2. [Cerințe](#cerințe)
3. [Instalare](#instalare)
4. [Actualizare](#actualizare)
5. [Folosire](#folosire)
6. [Configurare](#configurare)
7. [Securitate și parole](#securitate-și-parole)
8. [Cum funcționează](#cum-funcționează)
9. [Meteo](#meteo)
10. [Troubleshooting](#troubleshooting)
11. [Limitări](#limitări)
12. [Structura proiectului](#structura-proiectului)
13. [Credite](#credite)

## Funcții

**Control**
- Setarea temperaturii cu o zecimală (de exemplu 22.5), cu câmp numeric și butoane ±0.1 / ±0.5.
- **Mod iarnă / vară**: vara oprește zona de încălzire, iarna revine la modul de dinainte.
- **Program / Manual**, plus indicatorul „menținere temporară".
- **Aranjare personalizată**: cardurile se pot muta, ascunde, minimiza și redimensiona (per utilizator).
- **Bot Telegram** (opțional): stare, temperatură, mod, boost, index gaz, presetări cu butoane și alerte personalizabile per utilizator.
- **Limite temperatură**: 5 °C – 34,5 °C (limitele reale ale termostatului iT500), atât la setare manuală, cât și în programul orar.
- **Program orar săptămânal**: Luni–Duminică, până la 6 puncte pe zi (oră + temperatură în pași de 0,5 °C), bară colorată pe 24 h, copiere ziua → Lu–Vi / Sâ–Du / toate, copii de siguranță și restaurare.
- **Histerezis** (S15): se vede și se schimbă din „Setări și stare".
- Butoanele − și + de lângă câmpul de temperatură schimbă cu 0,1 °C.
- **Boost** 1, 2 sau 3 ore (pornește centrala imediat) și anulare.
- **Calibrare temperatură** de −3 la +3 °C, în pași de 0,5.
- **Trezește termostatul** (cere o raportare imediată).
- Comenzile sunt confirmate de termostat: aplicația îl trezește, trimite comanda și așteaptă să raporteze valoarea nouă.

**Stare și istoric**
- Colector care salvează în SQLite temperatura, valoarea setată și starea centralei (implicit la 120 s).
- Grafic cu temperatura, temperatura setată și perioadele de funcționare a centralei: 24 ore, 7 zile, 30 zile, 1 an, 5 ani.
- Ore de funcționare a centralei pe zi sau pe lună.
- Lista ciclurilor **pornire → oprire** cu durata fiecăruia.
- Indicatori: baterie termostat, gateway online, anti-îngheț, semnal radio.
- Panou „Date brute de la termostat" pentru diagnostic.
- Design modern cu mod **zi / noapte** (buton sus; implicit urmează setarea telefonului), grafice care își schimbă culorile odată cu tema.
- Chip „Anti-îngheț X °C" citit din setarea reală a termostatului (S09); „în acțiune" apare doar când e declanșat.
- Jurnal al scrierilor în panoul de diagnostic: vezi exact ce a trimis aplicația către termostat și când (la pornire: nimic).
- Data și ora (24 h, `ZZ.LL.AAAA · HH:mm`) lângă titlul „Acum".
- Butonul „Trezește" arată cronometrul și rezultatul (cu ora) sub el.

**Meteo**
- Temperatura de afară acum și prognoza pentru azi plus următoarele 10 zile, cu locație căutată de tine.
- Grafic **interior vs exterior** pe ultimele 10 zile.
- Grafic **ore de funcționare vs temperatura medie exterioară**, zilnic.

## Cerințe

- Docker și Docker Compose.
- Cont în aplicația Salus iT500 / iT500 Plus (emailul și parola cu care intri în aplicația mobilă).
- Acces la internet din container, către `sal-emea-p01-api.arrayent.com`, `api.open-meteo.com`, `geocoding-api.open-meteo.com` și `archive-api.open-meteo.com` (istoric exterior).

**Pe Windows (WSL):**
- Pornește **Docker Desktop** și așteaptă „Engine running".
- Activează integrarea WSL: Docker Desktop → Settings → Resources → WSL integration.
- Ține proiectul **în WSL** (`~/salus-plus`), nu pe `/mnt/c/...`. Pe NTFS `chmod 600` nu are efect real, deci secretele ar fi lizibile din Windows, iar build-ul e mai lent.

## Instalare

```bash
cd ~/salus-plus
./setup-secrets.sh           # creează secrets/ cu permisiuni 600
cp .env.example .env         # SALUS_DEVICE_ID e opțional
docker compose up -d --build # http://IP-HOMELAB:8085
curl -s localhost:8085/api/health
```

`setup-secrets.sh` îți cere:
1. emailul contului Salus,
2. parola contului Salus (folosită doar spre Salus),
3. o parolă **nouă** pentru dashboard, de minimum 10 caractere, salvată ca hash scrypt.

Se generează și o cheie de sesiune aleatoare. Te loghezi apoi în dashboard cu **emailul Salus și parola nouă a aplicației**.

`/api/health` trebuie să arate `"ok":true`. Lista `devices` conține dispozitivul tău.

## Actualizare

Codul se copiază în imagine la build, deci după orice schimbare de cod:

```bash
docker compose up -d --build
```

Secretele (`./secrets`) și istoricul (`./data`) sunt în afara imaginii și nu se pierd. Dacă pare că rulează tot codul vechi:

```bash
docker compose build --no-cache && docker compose up -d --force-recreate
```

Ia întotdeauna și `docker-compose.yml` din versiunea nouă: variabilele s-au schimbat în timp (de exemplu `SALUS_DEVICE_ID` e acum opțional).

## Folosire

| Element | Ce face |
|---|---|
| Câmp temperatură + **Setează** | Trimite temperatura dorită (5,0–34,5 °C, o zecimală; butoanele laterale ± schimbă cu 0,1). În mod Program menține valoarea până la următoarea schimbare programată; în mod Manual schimbă setpoint-ul manual. **Dacă modifici valoarea și nu apeși Setează, după ~8 secunde câmpul revine singur la temperatura din termostat** și apare un mesaj de anulare. |
| **Mod iarnă** (bifat) | Încălzirea activă. Revine la modul în care era termostatul, Program sau Manual. |
| **Mod vară** (debifat) | Oprește zona de încălzire. |
| **Program** | Termostatul rulează programul orar salvat în el. Îl poți vedea și edita în cardul **Program orar** (vezi secțiunea de mai sus). |
| **Manual** | O singură temperatură fixă, fără program. |
| **Boost** | Pornește încălzirea 1–3 ore, apoi revine singur la program. Centrala pornește imediat. |
| **Calibrare** | Corectează temperatura măsurată de termostat. Folosește-o doar dacă ai o diferență reală și constantă față de un termometru bun. |
| **Trezește termostatul** | Cere o raportare imediată. Consumă baterie, deci folosește-l rar. Citirile obișnuite vin din cloud și nu consumă baterie. |
| **Date brute** | Toate atributele raportate de termostat, cu vârsta fiecăruia. |

Mesajele de după comenzi apar într-o notificare fixă în josul ecranului.

Butoanele portocalii principale (**Setează**, **Salvează indexul**, **Salvează programul** etc.) se luminează, se ridică ușor și primesc un halo când treci cu cursorul peste ele sau le selectezi cu tastatura.

**Cardul Program orar** se deschide singur doar când termostatul e în modul **Program**. În modul **Manual** sau **Vară** rămâne închis (ca **Cont și termostate** și **Date brute**), cu mențiunea „inactiv: mod Manual / vară”, pentru că programul nu se aplică atunci. Modul vine de la termostat, citit la fiecare interogare: dacă îl schimbi din aplicația mobilă sau de pe termostat, cardul se deschide sau se închide singur la următoarea citire (cel mult ~30 de secunde). Poți oricând să-l deschizi manual ca să vezi sau să editezi programul; la deschidere se reîncarcă de la termostat, afară de cazul în care ai modificări nesalvate.

**Antetul paginii:** selectorul de termostat (doar dacă ai mai multe), **RO | EN**, tema zi/noapte, butonul **⚙ nume** (te duce direct la cardul **Cont și termostate**, pe care îl deschide) și butonul **⏻** de ieșire din cont. Sub antet apare mereu **numele și ID-ul (device id) termostatului selectat**, ca să știi pe ce dispozitiv faci setările. Numele îl poți schimba din **Cont și termostate** (butonul ✎). Când derulezi și primul card (data, ceasul, temperatura) nu se mai vede, apare în dreapta jos o săgeată **↑** care te duce înapoi sus.

## Configurare

Variabile în `docker-compose.yml`:

| Variabilă | Implicit | Rol |
|---|---|---|
| `SALUS_DEVICE_ID` | gol | Opțional, doar la prima pornire: termostatul creat din configurația veche. Gol = e descoperit automat. Termostatele noi se adaugă din interfață. |
| `POLL_SECONDS` | `120` | Interval de citire din cloud. |
| `TZ` | `Europe/Bucharest` | Fusul orar pentru zilele din rapoarte. |
| `HTTPS_ONLY` | nesetat | `1` dacă ești în spatele unui reverse proxy cu HTTPS (cookie `Secure`). |
| `DB_PATH` | `/data/salus.db` | Locul bazei SQLite. |
| `TELEGRAM_TOKEN_FILE` | `/run/secrets/telegram_token` | Tokenul botului Telegram (opțional; fișier gol = bot oprit). |

Secrete, ca fișiere în `./secrets/` (montate ca Docker secrets în `/run/secrets/`): `secret_key` (semnează sesiunile și criptează parolele Salus din baza de date), `telegram_token` (opțional) și, doar pentru prima pornire, `salus_user`, `salus_pass`, `app_password_hash`.

Doar pentru teste: `SALUS_BASE`, `OPEN_METEO_URL`, `GEOCODING_URL`, `TELEGRAM_API` schimbă adresele serviciilor; `TG_GRACE_SECONDS` și `TG_ALERT_EVERY` (secunde) schimbă ritmul alertelor.

## Securitate și parole

- Secretele sunt fișiere Docker secrets, nu variabile de mediu: nu apar în `docker inspect`.
- Parola Salus trebuie păstrată recuperabil, pentru că Salus o cere la fiecare login. În baza de date e **criptată** cu o cheie derivată din `secrets/secret_key`. Protecția e `chmod 600` pe `secrets/` și `secrets/` în `.gitignore`. Cine are root pe server și acces la ambele (baza de date și `secret_key`) le poate citi. Pe un server folosit și de alții, ține asta în minte și spune-le utilizatorilor.
- Fiecare utilizator are parolă proprie pentru dashboard, salvată doar ca hash (scrypt). Parola Salus nu e folosită pentru dashboard.
- După 10 încercări eșuate de login de la același IP în 15 minute, loginul se blochează temporar.
- Nu pune `secrets/` în backup necriptat. Fă backup la `./data/salus.db`: acolo sunt istoricul și parolele Salus criptate. Fără `secret_key` din același moment copia nu poate fi folosită, deci păstrează cheia separat și în siguranță.
- În afara rețelei locale folosește un reverse proxy cu HTTPS și setează `HTTPS_ONLY=1`.
- După un login respins de Salus, aplicația așteaptă 10 minute până la următoarea încercare, ca să nu blocheze contul.

**Schimbarea parolei dashboard-ului:** vezi [Parola uitată](#parola-uitată-dashboard). Fișierul `secrets/app_password_hash` nu mai contează după prima pornire.

Ca să deconectezi **toate** sesiunile deschise (altfel rămân valabile 90 de zile), schimbă cheia. Atenție: parolele Salus salvate se pierd și trebuie adăugate din nou:

```bash
head -c 48 /dev/urandom | base64 | tr -d '\n' > secrets/secret_key
docker compose restart
```

**Schimbarea parolei Salus** (după ce ai schimbat-o în aplicația mobilă): în **Cont și termostate** → **Adaugă termostat** alegi **Cont Salus nou**, introduci același email cu parola nouă și apeși **Caută dispozitive**, apoi **Adaugă selectate**. Parola salvată a contului se actualizează, iar termostatele deja adăugate rămân (istoricul se păstrează).

## Cum funcționează

Aplicația folosește API-ul Arrayent „App API" de la `sal-emea-p01-api.arrayent.com`, același ca aplicația mobilă:

| Pas | Apel |
|---|---|
| Login | `POST /acc/applications/SalusService/sessions` cu emailul și **MD5 al parolei** (cerut de protocol). Răspunde cu `securityToken` și `userId`. |
| Lista dispozitivelor | `getDeviceList` (XML). `devId` e identificatorul numeric; `devName` e numele de tip `STA...`. |
| Citire | `getDeviceAttributesWithValues` cu `devId`. Fiecare atribut vine cu `updTime`, momentul raportării de la termostat. |
| Scriere | `setMultiDeviceAttributes2`. Poate răspunde 500 deși scrierea a reușit; starea reală se vede la citirea următoare. |

Atribute folosite (temperaturile sunt în sutimi de grad):

| Atribut | Sens |
|---|---|
| `A84` / `A85` | temperatura camerei / temperatura setată |
| `A87` | releul centralei (1 = pornit) |
| `A89` | 1 = zona oprită (are prioritate asupra celorlalte) |
| `A92` | 1 = mod manual |
| `A88` | 1 = menținere temporară peste program |
| `A93` | setpoint manual |
| `A90` | anti-îngheț activ |
| `A91` | ore de boost rămase (scrie 1–3 pornește, 0 anulează) |
| `S17` | calibrare: 0…12 = −3…+3 °C, 6 = fără |
| `S03` | baterie (0 = ok) |
| `online`, `rfrssi` | gateway online, semnal radio |
| `F` | „mod refresh" N secunde: trezește termostatul |

**De ce datele pot fi vechi.** Termostatul e pe baterie și raportează către gateway doar când se schimbă o valoare. Aplicația citește copia din cloud, deci o citire nu consumă baterie, dar valoarea e la fel de veche ca ultima raportare. Dashboard-ul avertizează dacă ultima raportare e mai veche de 30 de minute. Fiecare comandă trezește termostatul (`F=60`) și așteaptă o raportare nouă; dacă nu vine în 20 de secunde, mesajul spune „trimis, neconfirmat încă".

**Vara/iarna.** „Vară" scrie doar `A89=1`. „Iarnă" scrie doar `A89=0`, deci termostatul revine la `A92`/`A88` așa cum erau. Un mod se schimbă cu scrieri separate, `A89` ultimul la ieșirea din oprit.

**Login.** Aplicația încearcă întâi fără antetul `Authorization` al tenant-ului Salus, apoi cu el, pentru că integrările comunitare diferă. Citirea trimite doar `devId`; `deviceTypeId` rămâne variantă de rezervă.

## Meteo

- Sursă: [Open-Meteo](https://open-meteo.com/) (fără cheie API, date CC BY 4.0, uz necomercial). Modelul „best match" alege automat modelul cu cea mai bună rezoluție pentru locație.
- Locația implicită e București. Cu **Schimbă locația** cauți orice oraș și rămâne salvat.
- Datele se păstrează 30 de minute în cache. Dacă Open-Meteo nu răspunde, se afișează ultimele date bune, marcate ca vechi.
- Ultimele 10 zile sunt valori de model pentru zona locației, **nu** măsurători ale unei stații: pot diferi cu 1–2 °C față de ce simți în fața casei. Sunt bune pentru tendință, nu pentru valori exacte.
- Prognoza e bună pe 3–5 zile și mai nesigură spre ziua 10.
- Graficele comparative arată doar zilele pentru care există istoric în `salus.db`.

## Troubleshooting

Primul pas e mereu:

```bash
curl -s localhost:8085/api/health
docker compose logs --tail=30
```

`health` arată `ok`, ultima interogare, ultima raportare a termostatului, eroarea (dacă e una) și lista `devices`. Nu conține parole.

### Docker nu pornește

**`failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine`**
Daemonul nu rulează. Pornește Docker Desktop și așteaptă „Engine running"; verifică integrarea WSL; confirmă cu `docker info`. Dacă eroarea rămâne cu `npipe`, rulează `docker context ls` și `docker context use default`.

**Permisiuni slabe pe secrete / build lent.** Proiectul e pe `/mnt/c/...`. Mută-l în WSL: `cp -r /mnt/c/Users/.../salus-plus ~/salus-plus`, rulează din nou `./setup-secrets.sh` acolo și șterge `secrets/` de pe `/mnt/c`.

### Dashboard-ul se deschide, dar e gol

Înseamnă că colectorul nu reușește să citească de la Salus. Vezi `error` din `health`:

| Eroare | Cauză și remediere |
|---|---|
| `ConnectTimeout` la `/public/login.php` | Cod vechi, care încă folosește portalul `salus-it500.com`, oprit definitiv. Pune versiunea nouă și rulează `docker compose up -d --build`. |
| `Salus a respins login-ul (HTTP 403) – Invalid login name or password (cod 101)` | Emailul sau parola nu sunt cele din aplicația mobilă. Vezi [Login respins](#login-respins-403). |
| `getDeviceAttributesWithValues: HTTP 500, Device does not exist. (cod 109)` | Cerere cu `deviceTypeId` respins sau `devId` greșit. Versiunea curentă cere doar `devId`. Verifică în `devices` că `id` e numărul (de exemplu `33574435`), nu numele `STA...`. |
| `getDeviceAttributesWithValues: HTTP 500` fără detaliu | Cod vechi, care nu afișa mesajul serverului. Fă rebuild. |
| `Niciun dispozitiv din cont nu expune temperatura camerei` | Contul are alte dispozitive decât termostatul; mesajul le listează. Fixează `SALUS_DEVICE_ID` cu `devId`-ul corect din `devices`. |
| `nu mai încerc login încă N s` | Protecția anti-blocare după un login respins. Corectează parola și rulează `docker compose restart` ca să nu aștepți 10 minute. |
| `Nu pot contacta Salus` / `ConnectTimeout` la `arrayent.com` | Containerul nu ajunge la internet sau la Salus. Verifică DNS și firewall-ul; din WSL: `curl -4 -sS -m 10 -o /dev/null -w "%{http_code}\n" https://sal-emea-p01-api.arrayent.com`. |

### Login respins (403)

1. **Testează direct la Salus**, cu emailul tău în loc de `EMAIL`:

   ```bash
   read -r -p "Email: " u; read -r -s -p "Parola Salus: " p; echo
   curl -s -o /tmp/r.json -w "HTTP %{http_code}\n" -X POST \
     https://sal-emea-p01-api.arrayent.com/acc/applications/SalusService/sessions \
     -H 'Content-Type: application/json' \
     -d "{\"username\":\"$u\",\"password\":\"$(printf %s "$p" | md5sum | cut -d' ' -f1)\"}"
   grep -o '"errorMessage":"[^"]*"' /tmp/r.json; rm /tmp/r.json; unset p u
   ```

   Greșeala frecventă: comanda lăsată cu textul `EMAIL` în loc de adresa ta produce același 403.
2. **HTTP 200**: contul e bun; problema e în secretele din container. Rulează verificarea `IDENTICE` / `DIFERITE` din secțiunea de parole și refă fișierul `secrets/salus_pass`.
3. **403 cu emailul corect**: confirmă parola în aplicația mobilă. Documentația integrării ZaBug notează că Salus elimină în tăcere caracterele speciale la crearea parolei, deși aplicația acceptă ambele forme: încearcă parola fără caracterele speciale.
4. Verifică emailul exact ca în aplicație (la prima instalare: `cat secrets/salus_user; echo`; pentru termostatele adăugate din interfață, emailul apare în **Cont și termostate**).
5. Spațiile de la începutul sau sfârșitul parolei sunt tăiate la citirea fișierului.
6. Dacă tot e respins, contul poate fi pe alt cloud (de exemplu aplicația Salus Smart Home, pentru iT600). Atunci e nevoie de alt API.

### Comenzile nu merg

**502 la comandă, cu mesajul din notificarea de jos.** Mesajul spune cauza: login respins, token expirat sau scriere refuzată. Dacă e un login respins, vezi secțiunea de mai sus.

**„trimis; termostatul nu a confirmat încă".** Normal pentru un termostat pe baterie: cloud-ul a primit comanda, dar termostatul nu a raportat încă valoarea nouă. Verifică mai târziu în aplicația Salus; dacă după câteva minute nu s-a aplicat, încearcă „Trezește termostatul".

**Termostatul a rămas în mod Manual.** Versiunile vechi ale comutatorului îl puneau mereu pe Manual. Apasă **Program** ca să revii la programul tău.

**Termostatul rotunjește temperatura.** Dacă trimiți 22.3 și raportează 22.5, mesajul îți spune ce a rămas setat. Folosește valori în pași de 0,5.

**Butonul „Trezește termostatul" pare că nu face nimic.** Răspunsul apare în notificarea fixă de jos și poate dura până la 20 de secunde. Dacă termostatul nu raportează în acest timp, mesajul îți spune.

### Indicatori „necunoscut"

Baterie, gateway sau semnal apar ca „necunoscut" când termostatul nu trimite atributul respectiv. Deschide **Date brute de la termostat** și vezi ce raportează. Lista atributelor din dispozitivul tău ne arată ce poate fi afișat.

### Interfața pare veche sau butoane fără efect (locație, diagnostic „Se încarcă…")

După un update, browserul poate folosi un `app.js` vechi din cache cu un `index.html` nou: panoul de diagnostic rămâne la „Se încarcă…", iar „Schimbă locația" nu face nimic. Versiunea curentă trimite `Cache-Control: no-cache` și versionează fișierele, deci problema nu se mai repetă. Dacă o vezi totuși: reîncarcă forțat pagina (Ctrl+Shift+R, pe telefon șterge datele site-ului) și verifică că ai făcut `docker compose up -d --build`.

### Termostatul arată „Parola Salus salvată nu poate fi citită”

`secrets/secret_key` s-a schimbat după ce parola a fost salvată. Șterge termostatul din **Cont și termostate** și adaugă-l din nou (istoricul acelui termostat se șterge odată cu el), sau pune înapoi vechea cheie.

### Meteo

- **Eroare în panoul meteo**: containerul nu ajunge la `api.open-meteo.com` sau `geocoding-api.open-meteo.com`. Testează din container: `docker compose exec salus-plus python -c "import httpx;print(httpx.get('https://api.open-meteo.com/v1/forecast?latitude=45&longitude=25&current=temperature_2m').status_code)"`.
- **Locație greșită**: locația implicită e București. Apasă **Schimbă locația** și caută orașul tău.

### Programul orar nu se poate edita

Mesajul din card spune motivul:
- **„Termostatul nu raportează programul (lipsesc A00…)":** contul tău nu returnează atributele programului. Vezi în „Date brute" dacă există `A00`–`A06`. Dacă lipsesc, programul se poate edita doar din aplicația Salus.
- **„Nu pot reproduce exact programul din <zi>":** formatul diferă de ce am înțeles. Aplicația nu scrie, ca să nu strice programul. Trimite-mi valorile `A00`–`A06` din „Date brute" ca să adaptez codul.
- **„Nu știu cum marchează termostatul punctele nefolosite":** toate zilele au deja 6 puncte, deci nu am văzut un punct gol; folosește exact 6 puncte pe zi.
- După salvare apare „neconfirmat": cloud-ul a primit programul, dar termostatul nu l-a raportat încă. Apasă „Reîncarcă" peste câteva minute sau „Trezește termostatul".

### „Prea multe puncte pentru granularitatea aleasă"

Intervalul și granularitatea ar produce peste 3000 de puncte (de exemplu 1 an la 1 oră). Alege o granularitate mai mare sau un interval mai scurt.

### „Exterior indisponibil"

Graficele cu exterior iau istoricul de la `archive-api.open-meteo.com`. Dacă containerul nu ajunge la acest host, apare mesajul, iar graficul arată doar interiorul.

### Grafice goale sau scurte

Istoricul începe din ziua în care pornește colectorul. Nu există istoric retroactiv de la Salus. După câteva ore apar curbele zilei; graficul pe 5 ani se umple în timp.

## Limitări

- **Programul orar** (zile și ore) și **apa caldă** nu sunt incluse: nu se știe cum le scrie aplicația mobilă. O variantă ar fi analiza traficului aplicației.
- Boost-ul pornește centrala imediat și nu a fost verificat de comunitate pe toate modelele.
- Temperatura de afară e o valoare de model, nu o măsurătoare.
- Rezoluția ciclurilor pornire/oprire e egală cu intervalul de citire (`POLL_SECONDS`).
- API-ul Salus e neoficial și poate fi schimbat sau retras de Salus în orice moment.

## Structura proiectului

```
app/main.py            API FastAPI, colector, autentificare, endpoint-uri
app/salus_client.py    client Salus (login, citire, comenzi, confirmare)
app/weather.py         meteo Open-Meteo (căutare locație, prognoză, cache)
app/db.py              SQLite: utilizatori, conturi Salus, termostate, citiri, cicluri
app/workers.py         un Worker pe termostat: client Salus, buclă de citire, stare
app/telegram_bot.py    botul Telegram: comenzi, butoane, alerte, legare conturi
app/gas.py             consumul de gaz din indexurile contorului (zilnic, grade-zi, împărțire încălzire/apă caldă)
app/crypto.py          criptarea parolelor Salus din baza de date
app/admin.py           comenzi de administrare (resetare parolă, listare, creare admin)
app/buckets.py         granularitate și intervale pentru grafice
app/schedule.py        decodare/codare program orar (A00–A06) și verificări de siguranță
app/i18n.py            traducere RO→EN a mesajelor serverului (antet X-Lang)
app/secrets_util.py    secrete din fișiere, hash scrypt pentru parola dashboard-ului
app/hashpw.py          generează hash pentru parola dashboard-ului
static/                dashboard (index.html, app.js, i18n.js, Chart.js local, login.html)
tests/mock_salus.py    backend Arrayent simulat, pentru teste locale
tests/mock_meteo.py    Open-Meteo simulat, pentru teste locale
tests/mock_telegram.py API-ul Telegram Bot simulat, pentru teste locale
setup-secrets.sh       creează fișierele de secrete
docker-compose.yml     serviciul, secretele, volumul ./data
```

Endpoint-urile per termostat primesc termostatul prin antetul `X-Th` (implicit primul al utilizatorului). Endpoint-uri principale (necesită autentificare): `GET /api/state`, `/api/history`, `/api/runtime`, `/api/cycles`, `/api/weather`, `/api/diag`; `/api/schedule` (GET/POST), `/api/outdoor`; `/api/me`; `POST /api/salus/discover`, `/api/thermostats`, `/api/me/password`; admin: `/api/admin/users`; `POST /api/setpoint`, `/api/mode`, `/api/boost`, `/api/boost/cancel`, `/api/offset`, `/api/refresh`, `/api/location`. Telegram: `GET /api/telegram`, `POST /api/telegram/code`, `/api/telegram/alerts`, `/api/telegram/test`, `DELETE /api/telegram/chats/{id}`; presetări: `GET/POST /api/presets`. Factură gaz: `GET /api/gas/bill?date_from=&date_to=`, `GET/POST /api/gas/bill-config`. Centrală: `GET/POST /api/boiler`, `DELETE /api/boiler/{id}`. `GET /api/health` e public.

## Credite

Fluxul de autentificare, atributele și regulile de comandă vin din integrările comunitare pentru Home Assistant:
[ZaBug/salus-it500](https://github.com/ZaBug/salus-it500), [ladamczyk-it/salus-it500](https://github.com/ladamczyk-it/salus-it500), [Kosztyk/salusfy](https://github.com/Kosztyk/salusfy) și [gvasilakiss/salus-it500](https://github.com/gvasilakiss/salus-it500). Datele meteo: [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0).
