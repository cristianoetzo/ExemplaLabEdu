# ExemplaLabEdu

Gestionale per agenzie formative. Versione **1.0.1**.

## Avvio
```bash
docker compose up -d --build
```
Aprire `http://IP_DEL_SERVER:8000`.

Al primo avvio viene mostrata la procedura per creare l'account amministratore. La password deve contenere almeno 12 caratteri. Dopo la configurazione, l'accesso avviene dalla pagina di login.

## Persistenza e sicurezza
- Database SQLite in `./data/exemplalabedu.db`.
- Chiave di sessione in `./data/session.secret`: non eliminarla e non condividerla.
- La cartella `./data` deve essere inclusa nei backup.
- Sessioni con cookie HttpOnly, SameSite=Lax e durata massima di 8 ore.
- Password protette con PBKDF2-HMAC-SHA256.
- Token CSRF sui moduli di autenticazione e amministrazione.
- Gli account possono essere creati e disattivati dall'amministratore.

## Ruoli iniziali
Amministratore, Coordinatore, Segreteria, Docente, Amministrazione e Sola lettura. Le autorizzazioni specifiche dei moduli saranno implementate insieme ai rispettivi moduli.

## Stack
Python 3.12, FastAPI, SQLAlchemy, SQLite e Jinja2.

## Moduli pianificati
Corsi ed edizioni, allievi, docenti, calendario e lezioni, presenze, documenti ed esami, amministrazione e rendicontazione.
