# ExemplaLabEdu

Gestionale per agenzie formative. Versione iniziale 1.0.0.

## Avvio
```bash
docker compose up -d --build
```
Aprire http://IP_DEL_SERVER:8000

I dati persistenti sono conservati in `./data`. Non eliminare questa cartella durante gli aggiornamenti.

## Stack
- Python 3.12
- FastAPI
- SQLAlchemy
- SQLite (database iniziale)
- Jinja2

## Moduli previsti
Corsi ed edizioni, allievi, docenti, calendario e lezioni, presenze, documenti ed esami, amministrazione e rendicontazione.
