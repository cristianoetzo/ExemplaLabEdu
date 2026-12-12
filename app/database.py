import os
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./data/exemplalabedu.db")

# Configurazione SQLite ottimizzata per ZimaOS + WAL mode
def get_connection_string():
    """Restituisce URL con parametri ottimizzati per SQLite"""
    if DATABASE_URL.startswith("sqlite"):
        return f"{DATABASE_URL}?mode=wal&cache=shared&check_same_thread=False"
    return DATABASE_URL

engine = create_engine(get_connection_string(), future=True)

# Disabilita journal_mode DELETE (più lento in scrittura parallela)
@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_conn, connection_record):
    """Applica PRAGMA per ottimizzare SQLite"""
    cursor = dbapi_conn.cursor()
    
    # WAL mode: migliore concorrenza e performance
    cursor.execute("PRAGMA journal_mode=WAL;")
    
    # Synchronous NORMAL: leggermente meno sicuro ma più veloce (OK per ZimaOS)
    cursor.execute("PRAGMA synchronous=NORMAL;")
    
    # Temp store in memory: migliora performance query
    cursor.execute("PRAGMA temp_store=MEMORY;")
    
    # Cache size: aumenta buffer per ridurre I/O
    cursor.execute(f"PRAGMA cache_size=-20000;")  # ~20MB
    
    # Foreign keys enforcement
    cursor.execute("PRAGMA foreign_keys=ON;")

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Funzione per verificare integrità database
import sqlite3
from pathlib import Path

def verify_database_integrity():
    """Verifica integrità file SQLite"""
    db_path = Path(__file__).parent.parent / "data" / "exemplalabedu.db"
    
    if not db_path.exists():
        return False, "Database non trovato"
    
    try:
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