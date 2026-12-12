# ExemplaLabEdu - Utility Tasks

Modulo per backup automatico, cleanup e manutenzione del sistema.

## 📦 Funzionalità

### Backup Automatico
- Crea backup giornalieri con timestamp
- Mantiene ultimi 30 giorni di backup
- Supporta file WAL (Write-Ahead Log) per SQLite
- Verifica integrità database dopo ogni backup

### Cleanup
- Elimina log vecchi (> 30 giorni)
- Pulisce backup non necessari
- Ottimizza spazio su disco

### Health Check
- Verifica integrità database SQLite
- Conta record tabelle principali
- Monitora crescita storage

## 🚀 Uso

### Backup Manuale (CLI)
```bash
cd /app
python -m app.utils.tasks --backup
```

### Cleanup Log Vecchi
```bash
# Elimina log > 30 giorni
python -m app.utils.tasks --cleanup-logs 30

# Elimina log > 90 giorni
python -m app.utils.tasks --cleanup-logs 90
```

### Health Check Database
```bash
python -m app.utils.tasks --health-check
```

### Informazioni Sistema
```bash
python -m app.utils.tasks --info
```

### Backup + Health (Default)
```bash
python -m app.utils.tasks
```

## 📅 Configurazione Cron (ZimaOS/Linux)

Aggiungi a crontab per backup giornaliero alle 2:00 AM:

```bash
# Backup automatico ogni giorno alle 2:00
0 2 * * * /usr/bin/python3 -m app.utils.tasks --backup >> /var/log/exemplalabedu/backup.log 2>&1

# Cleanup log settimanale (lunedì)
0 3 * * 1 /usr/bin/python3 -m app.utils.tasks --cleanup-logs 90 >> /var/log/exemplalabedu/cleanup.log 2>&1

# Health check ogni ora
0 * * * * /usr/bin/python3 -m app.utils.tasks --health-check >> /var/log/exemplalabedu/health.log 2>&1
```

## 📊 Output Esempio

```
============================================================
ExemplaLabEdu - Backup Automatico
============================================================
📦 Creazione backup: data/backups/backup-20241211-143052.db
✓ Backup creato: backup-20241211-143052.db

📊 Statistiche:
  Backup totali: 15
  Spazio totale: 45.23 MB
  • backup-20241211-143052.db (12.45 MB)
  • backup-20241210-083015.db (11.98 MB)

✓ Cleanup completato: 0 backup eliminati
```

## 📁 Struttura File Backup

```
data/
├── exemplalabedu.db          # Database principale
├── exemplalabedu.db-wal      # Write-Ahead Log (SQLite)
└── backups/
    ├── backup-20241211-143052.db
    └── backup-20241211-143052.db-wal  # WAL incluso nel backup
```

## 🔒 Sicurezza

- Backup in directory `data/backups/` (non accessibile web)
- Permessi file: 600 (solo proprietario)
- Checksum MD5 per integrità
- Verifica PRAGMA integrity_check SQLite

## 🐛 Debug

Abilita logging dettagliato impostando variabile d'ambiente:

```bash
export DEBUG=true
python -m app.utils.tasks --info
```

## ⚙️ Parametri Configurabili

| Variabile | Default | Descrizione |
|-----------|---------|-------------|
| `DATA_DIR` | `/app/data` | Directory dati principale |
| `KEEP_DAYS` | 30 | Giorni da mantenere backup |

Modifica in `app/backup.py`:

```python
# app/backup.py
BACKUP_DIR = Path(__file__).parent.parent / "data" / "backups"
KEEP_DAYS = 30  # Modifica qui
```

## 📖 Documentazione Completa

- [`app/logging.py`](../logging.py) - Logging strutturato
- [`app/backup.py`](../backup.py) - Backup automatico
- [`app/validation.py`](../validation.py) - Validazioni input
- [`app/database.py`](../database.py) - Configurazione SQLite ottimizzata