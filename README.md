# trello-kupit-webhook
Služba pre Trello, scenáre a natáčacie plány.

Na nástenkách Dunaj – Rekvizity a RIVERDALE pridaj `!!!` na začiatok položky
checklistu, napríklad `!!! Stolová lampa`. V zozname ToDo na tej istej nástenke
vznikne jedna karta na položku s odkazom na zdrojovú kartu. Pravidlo funguje
aj pri pridaní novej označenej položky. Termín zo zdrojovej karty sa zapíše do
popisu a do poľa dátumu splnenia kópie, podľa ktorého sa dá zoznam zoradiť.
Widget „Na vybavenie“ zobrazuje pôvodnú položku checklistu.

Zelená fajka na ToDo karte zaškrtne túto položku checklistu. Zmena stavu
checklistu sa prenesie na prepojenú kartu vrátane opätovného otvorenia.
Aplikácia Rekvizity od verzie 0.1.26 odosiela fajku v položke `!!!`
do checklistu pomocou používateľovho Trello tokenu s oprávnením `read,write`.
Widget načíta zmeny z Trella pri ďalšej plánovanej alebo ručnej obnove.

Značka `[z]` už nespúšťa kopírovanie do Trello ToDo ani Microsoft To Do.
Staré synchronizačné endpointy `/api/sync-<project>-prop-cards` a
`/api/sync-<project>-microsoft-todo` vracajú HTTP 410.

## Microsoft To Do

### Súhrn rekvizít na naplánované natáčanie (hlavný ranný systém)

`POST /api/shooting-props-brief/<project>?mode=dry-run&days=5` číta dátumové
stĺpce, obrazové karty a všetky ich checklisty, nie zoznam Trello ToDo.
Projekty: `dunaj`, `dok4`, `riverdale`; existujúca hlavička `X-Microsoft-Sync-Key`.
Predvolené okno je dnešok a štyri ďalšie dni v Europe/Bratislava. Voliteľné
`as_of=YYYY-MM-DD` umožňuje začať napríklad zajtrajškom pri večernej príprave.

Súhrn obsahuje spoločný zoznam presne zhodných názvov rekvizít s výskytmi
v obrazoch, podrobnosti podľa obrazov, SET, kontinuitu, porady, otázky,
ručné doplnenia a denné prípravné poznámky. Zaškrtnuté rekvizity zostávajú
viditeľné. Prázdne REKVIZITY znamenajú potrebu kontroly scenára. Systém
neodvodzuje nové predmety zo samotných dialógov a nesčítava množstvá naslepo.

`mode=apply&limit=2` vytvorí alebo aktualizuje najviac dva denné súhrny
v samostatnom Microsoft zozname **Natáčanie – rekvizity**. Volanie opakovať,
kým `remaining=0`, a overiť dry-run bez zmien. Stabilná identita je projekt,
dátum a časť; dlhé dni sa rozdelia bez straty textu. Dokončené úlohy sa
neotvárajú, ručné poznámky mimo automatického bloku sa zachovajú. Trello sa
týmto systémom nemení. Staré denné súhrny zostávajú ako história.

Pre denný súhrn používa služba tieto nastavenia Microsoft Graph:

```env
MICROSOFT_CLIENT_ID=
MICROSOFT_CLIENT_SECRET=
MICROSOFT_REFRESH_TOKEN=
MICROSOFT_AUTHORITY=consumers
TODO_LIST_ID=
```
