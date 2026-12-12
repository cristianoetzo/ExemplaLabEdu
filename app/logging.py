"""
Modulo di Logging Strutturato per ExemplaLabEdu
Compatibile con SQLite e ZimaOS
"""

import logging
import os
from pathlib import Path
from datetime import datetime
import json

# Configurazione directory log
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

# Logger principale
logger = logging.getLogger("exemplalabedu")

def get_daily_logger():
    """Restituisce logger con file giornaliero"""
    date_str = datetime.now().strftime("%Y-%m-%d")
    log_file = LOG_DIR / f"{date_str}.log"
    
    # Configura formatter
    logging.basicConfig(
        filename=str(log_file),
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - [%(name)s] - %(message)s",
        datefmt="%d/%m/%Y %H:%M:%S"
    )
    
    return logger

# Helper functions per logging strutturato
def log_info(message: str, **kwargs):
    """Log livello INFO con dati aggiuntivi"""
    extra_data = json.dumps(kwargs) if kwargs else ""
    logger.info(f"{message} | {extra_data}")

def log_error(message: str, details=None, exc_info=False):
    """Log livello ERROR con dettagli opzionali"""
    error_msg = f"ERROR: {message}"
    
    extra_data = {}
    if details:
        extra_data["details"] = json.dumps(details)
    if exc_info and isinstance(details, Exception):
        extra_data["exception"] = str(details)
    
    log_info(error_msg, **extra_data)

def log_warning(message: str, **kwargs):
    """Log livello WARNING"""
    log_info(f"WARNING: {message}", **kwargs)

def log_debug(message: str, **kwargs):
    """Log livello DEBUG (disabilitato in produzione)"""
    if os.getenv("DEBUG", "false").lower() == "true":
        log_info(f"DEBUG: {message}", **kwargs)

# Log specifici per moduli critici
def log_auth_event(action: str, username: str = None, success: bool = True):
    """Log eventi di autenticazione"""
    user_info = f"user={username}" if username else "anonymous"
    status = "success" if success else "failed"
    log_info(f"AUTH [{status}] {action} - {user_info}")

def log_database_event(action: str, table: str = None, record_id: int = None):
    """Log eventi database critici"""
    info = f"{table}"
    if record_id:
        info += f"#{record_id}"
    log_info(f"DB [{action}] {info}")

def log_file_operation(operation: str, file_path: str = None, size_bytes: int = 0):
    """Log operazioni su file"""
    path_info = Path(file_path).name if file_path else "unknown"
    size_str = f"{size_bytes} bytes" if size_bytes > 0 else ""
    log_info(f"FILE [{operation}] {path_info} - {size_str}")

# Log di avvio applicazione
def startup_log():
    """Log all'avvio dell'applicazione"""
    db_path = Path(__file__).parent.parent / "data" / "exemplalabedu.db"
    
    logger.info("=" * 60)
    logger.info("ExemplaLabEdu - Avvio Applicazione")
    logger.info(f"Versione: {get_version()}")
    logger.info(f"Dati DB: {'Presenti' if db_path.exists() else 'Nuovi'}")
    
    # Verifica integrità database
    integrity_ok, msg = verify_database_integrity()
    logger.info(f"Integrità DB: {msg}")
    
    logger.info("=" * 60)

def get_version():
    """Restituisce versione applicazione"""
    VERSION_FILE = Path(__file__).parent.parent / "VERSION"
    if VERSION_FILE.exists():
        return VERSION_FILE.read_text().strip()
    return "unknown"

# Funzione per verificare integrità database (duplicata da database.py)
def verify_database_integrity():
    """Verifica integrità file SQLite"""
    db_path = Path(__file__).parent.parent / "data" / "exemplalabedu.db"
    
    if not db_path.exists():
        return False, "Database non trovato"
    
    try:
        import sqlite3
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        
        # Run integrity check
        cursor.execute("PRAGMA integrity_check;")
        result = cursor.fetchone()[0]
        
        if result == "ok":
            return True, "Database integro"
        else:
            return False, f"Problemi database: {result}"
    except Exception as e:
        return False, str(e)

# Log di chiusura applicazione
def shutdown_log():
    """Log alla chiusura dell'applicazione"""
    logger.info("=" * 60)
    logger.info("ExemplaLabEdu - Chiusura Applicazione")
    logger.info(f"Totale sessioni oggi: {get_session_count()}")
    logger.info("=" * 60)

def get_session_count():
    """Conta sessioni attive oggi (utile per debug)"""
    try:
        db_path = Path(__file__).parent.parent / "data" / "exemplalabedu.db"
        if not db_path.exists():
            return 0
        
        import sqlite3
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        
        # Conta utenti con login oggi
        today = datetime.now().strftime("%Y-%m-%d")
        cursor.execute("""
            SELECT COUNT(*) FROM users 
            WHERE last_login LIKE ? || '%'
        """, (today,))
        
        count = cursor.fetchone()[0]
        conn.close()
        return count
    except:
        return 0

# Log di errore critico con stack trace
def log_critical_error(message: str, exc_info=None):
    """Log errori critici che bloccano l'applicazione"""
    logger.error("=" * 60)
    logger.error(f"CRITICAL ERROR: {message}")
    if exc_info and isinstance(exc_info, Exception):
        import traceback
        logger.error(traceback.format_exc())
    logger.error("=" * 60)