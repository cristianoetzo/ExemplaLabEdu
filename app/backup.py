"""
Modulo di Backup Automatico per ExemplaLabEdu
Compatibile con SQLite e ZimaOS
"""

import sqlite3
import shutil
from pathlib import Path
from datetime import datetime, timedelta
import os
import hashlib

# Configurazione backup
BACKUP_DIR = Path(__file__).parent.parent / "data" / "backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

# Mantieni ultimi N giorni di backup
KEEP_DAYS = 30

def get_database_path():
    """Restituisce percorso database principale"""
    return Path(__file__).parent.parent / "data" / "exemplalabedu.db"

def create_daily_backup():
    """Crea backup giornaliero automatico"""
    db_path = get_database_path()
    
    if not db_path.exists():
        print("⚠ Database non trovato - nessun backup necessario")
        return False
    
    # Nome file con timestamp
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_name = f"backup-{timestamp}.db"
    
    wal_file = db_path.with_suffix("-wal")
    shm_file = db_path.with_suffix("-shm")
    
    # Crea percorso backup
    backup_path = BACKUP_DIR / backup_name
    
    try:
        print(f"📦 Creazione backup: {backup_path}")
        
        # Backup file principale
        shutil.copy2(db_path, backup_path)
        
        # Backup WAL (Write-Ahead Log) se esiste
        if wal_file.exists():
            shutil.copy2(wal_file, backup_path.with_suffix("-wal"))
        
        print(f"✓ Backup creato: {backup_name}")
        return True
        
    except Exception as e:
        print(f"✗ Errore backup: {e}")
        raise

def create_backup_on_change():
    """Crea backup quando rileva modifiche significative"""
    db_path = get_database_path()
    
    if not db_path.exists():
        return False
    
    # Controlla dimensione database
    current_size = db_path.stat().st_size
    
    # Se il DB è cresciuto significativamente (> 1MB)
    if current_size > 1024 * 1024:
        print(f"📦 Backup triggerato (DB size: {current_size} bytes)")
        return create_daily_backup()
    
    return False

def cleanup_old_backups():
    """Elimina backup più vecchi di KEEP_DAYS giorni"""
    today = datetime.now().date()
    cutoff_date = today - timedelta(days=KEEP_DAYS)
    
    deleted_count = 0
    
    for backup_file in BACKUP_DIR.glob("backup-*.db"):
        # Estrai data dal nome file
        try:
            filename = backup_file.stem  # es. "backup-20241211-143052"
            
            if not filename.startswith("backup-"):
                continue
            
            date_part = filename.split("-")[1]  # 20241211
            backup_date = datetime.strptime(date_part, "%Y%m%d").date()
            
            if backup_date < cutoff_date:
                print(f"🗑 Eliminando backup vecchio: {backup_file.name}")
                backup_file.unlink()
                
                # Elimina anche WAL associato
                wal_file = backup_file.with_suffix("-wal")
                if wal_file.exists():
                    wal_file.unlink()
                
                deleted_count += 1
                
        except Exception as e:
            print(f"⚠ Errore elaborazione file {backup_file.name}: {e}")
    
    print(f"✓ Cleanup completato: {deleted_count} backup eliminati")
    return deleted_count

def list_recent_backups(limit=5):
    """Restituisce lista dei backup più recenti"""
    backups = []
    
    for f in BACKUP_DIR.glob("backup-*.db"):
        try:
            filename = f.stem
            if not filename.startswith("backup-"):
                continue
            
            date_part = filename.split("-")[1]
            timestamp = datetime.strptime(date_part, "%Y%m%d")
            
            backups.append({
                "path": str(f),
                "name": f.name,
                "timestamp": timestamp,
                "size_bytes": f.stat().st_size
            })
        except:
            continue
    
    # Ordina per data (più recenti prima)
    backups.sort(key=lambda x: x["timestamp"], reverse=True)
    
    return backups[:limit]

def get_backup_info():
    """Restituisce informazioni statistiche sui backup"""
    stats = {
        "total_backups": len(list(BACKUP_DIR.glob("backup-*.db"))),
        "total_size_bytes": 0,
        "oldest_date": None,
        "newest_date": None
    }
    
    for f in BACKUP_DIR.glob("backup-*.db"):
        try:
            filename = f.stem
            if not filename.startswith("backup-"):
                continue
            
            date_part = filename.split("-")[1]
            timestamp = datetime.strptime(date_part, "%Y%m%d")
            
            stats["total_size_bytes"] += f.stat().st_size
            
            if stats["oldest_date"] is None or timestamp < stats["oldest_date"]:
                stats["oldest_date"] = timestamp
            if stats["newest_date"] is None or timestamp > stats["newest_date"]:
                stats["newest_date"] = timestamp
                
        except:
            continue
    
    return stats

def verify_backup_integrity(backup_path):
    """Verifica integrità file backup SQLite"""
    try:
        conn = sqlite3.connect(str(backup_path))
        cursor = conn.cursor()
        
        # Run integrity check
        cursor.execute("PRAGMA integrity_check;")
        result = cursor.fetchone()[0]
        
        if result == "ok":
            return True, "Backup integro"
        else:
            return False, f"Problemi backup: {result}"
            
    except Exception as e:
        return False, str(e)

def get_database_checksum():
    """Genera checksum del database attuale per tracciare modifiche"""
    db_path = get_database_path()
    
    if not db_path.exists():
        return None
    
    # Calcola hash MD5 del file
    md5_hash = hashlib.md5()
    with open(db_path, "rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            md5_hash.update(chunk)
    
    return md5_hash.hexdigest()

# Funzione per backup manuale (es. via API o CLI)
def manual_backup():
    """Esegue backup immediato"""
    print("🔄 Backup manuale in corso...")
    create_daily_backup()
    cleanup_old_backups()
    print("✓ Backup completato")

if __name__ == "__main__":
    # Test funzioni backup
    print("=" * 60)
    print("ExemplaLabEdu - Utility Backup")
    print("=" * 60)
    
    # Lista ultimi backup
    backups = list_recent_backups(5)
    if backups:
        print("\n📋 Ultimi backup:")
        for b in backups:
            size_mb = b["size_bytes"] / (1024 * 1024)
            print(f"  • {b['name']} ({size_mb:.2f} MB) - {b['timestamp'].strftime('%d/%m/%Y %H:%M')}")
    else:
        print("\n⚠ Nessun backup trovato")
    
    # Statistiche
    stats = get_backup_info()
    if stats["total_backups"] > 0:
        print(f"\n📊 Statistiche:")
        print(f"  Totale backup: {stats['total_backups']}")
        total_mb = stats["total_size_bytes"] / (1024 * 1024)
        print(f"  Spazio totale: {total_mb:.2f} MB")
        
        if stats["oldest_date"]:
            print(f"  Vecchio backup: {stats['oldest_date'].strftime('%d/%m/%Y')}")
        if stats["newest_date"]:
            print(f"  Nuovo backup: {stats['newest_date'].strftime('%d/%m/%Y')}")
    
    # Verifica integrità ultimo backup
    if backups:
        ok, msg = verify_backup_integrity(BACKUP_DIR / backups[0]["name"])
        print(f"\n✓ Integrità ultimo backup: {msg}")