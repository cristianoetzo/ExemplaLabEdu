"""
Utility Tasks per ExemplaLabEdu
Backup automatico, cleanup e manutenzione
Compatibile con SQLite e ZimaOS
"""

import os
from pathlib import Path
from datetime import datetime, timedelta
from .backup import (
    create_daily_backup, 
    cleanup_old_backups, 
    list_recent_backups,
    get_backup_info,
    verify_backup_integrity
)
from .logging import log_info, log_error

# ============================================================================
# BACKUP AUTOMATICO
# ============================================================================

def run_daily_backup():
    """Esegue backup giornaliero + cleanup"""
    try:
        print("\n" + "=" * 60)
        print("ExemplaLabEdu - Backup Automatico")
        print("=" * 60)
        
        # Crea backup
        create_daily_backup()
        
        # Cleanup vecchi backup
        deleted = cleanup_old_backups()
        
        # Info statistiche
        stats = get_backup_info()
        backups = list_recent_backups(3)
        
        print("\n📊 Statistiche:")
        print(f"  Backup totali: {stats['total_backups']}")
        if stats["total_size_bytes"] > 0:
            size_mb = stats["total_size_bytes"] / (1024 * 1024)
            print(f"  Spazio totale: {size_mb:.2f} MB")
        
        if backups:
            for b in backups:
                size_mb = b["size_bytes"] / (1024 * 1024)
                print(f"  • {b['name']} ({size_mb:.2f} MB)")
        
        log_info("Backup automatico completato", 
                 backup_count=stats['total_backups'],
                 deleted_backups=deleted)
        
        return True
        
    except Exception as e:
        log_error("Errore durante backup automatico", details=str(e))
        print(f"✗ Errore backup: {e}")
        return False


# ============================================================================
# CLEANUP E MANUTENZIONE
# ============================================================================

def cleanup_old_logs(days=30):
    """Elimina file log più vecchi di N giorni"""
    LOG_DIR = Path(__file__).parent / "logs"
    
    if not LOG_DIR.exists():
        return 0
    
    cutoff_date = datetime.now().date() - timedelta(days=days)
    deleted_count = 0
    
    for log_file in LOG_DIR.glob("*.log"):
        try:
            file_date = datetime.strptime(log_file.stem, "%Y-%m-%d").date()
            
            if file_date < cutoff_date:
                print(f"🗑 Eliminando log vecchio: {log_file.name}")
                log_file.unlink()
                deleted_count += 1
                
        except Exception as e:
            continue
    
    return deleted_count


def cleanup_old_sessions():
    """Pulisce sessioni orfane (non usate da > 24 ore)"""
    from .database import SessionLocal, engine
    from sqlalchemy import text
    
    try:
        with SessionLocal() as db:
            # SQLite non ha tabelle sessioni native
            # Qui andrebbe implementato con una tabella sessions se necessario
            print("✓ Nessun cleanup sessioni necessario (SQLite)")
            return 0
            
    except Exception as e:
        log_error("Errore cleanup sessioni", details=str(e))
        return 0


def verify_database_health():
    """Verifica salute database"""
    from .database import get_db, verify_database_integrity
    
    try:
        # Verifica integrità
        ok, msg = verify_database_integrity()
        
        if not ok:
            log_error("Database non integro", details=msg)
            return False
        
        # Conta record per tabelle principali
        with get_db() as db:
            tables = {
                'users': models.User,
                'courses': models.Course,
                'course_editions': models.CourseEdition,
                'students': models.Student,
                'teachers': models.Teacher,
            }
            
            stats = {}
            for table_name, model in tables.items():
                count = db.scalar(select(func.count()).select_from(model)) or 0
                stats[table_name] = count
            
            log_info("Health check database", 
                     users=stats.get('users', 0),
                     courses=stats.get('courses', 0),
                     editions=stats.get('course_editions', 0))
            
            return True
            
    except Exception as e:
        log_error("Errore health check database", details=str(e))
        return False


# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def get_system_info():
    """Restituisce informazioni sul sistema"""
    import platform
    
    info = {
        "os": platform.system(),
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "cpu_count": os.cpu_count() or 1,
    }
    
    # Versione app
    VERSION_FILE = Path(__file__).parent.parent / "VERSION"
    if VERSION_FILE.exists():
        info["app_version"] = VERSION_FILE.read_text().strip()
    
    return info


def get_storage_info():
    """Restituisce informazioni su storage"""
    import shutil
    
    data_dir = Path(__file__).parent.parent / "data"
    
    info = {
        "total_size_bytes": 0,
        "backup_count": 0,
        "log_count": 0,
    }
    
    if data_dir.exists():
        for item in data_dir.iterdir():
            try:
                if item.is_file():
                    info["total_size_bytes"] += item.stat().st_size
                
                # Conta backup
                if item.name.startswith("backup-"):
                    info["backup_count"] += 1
                
                # Conta log
                elif item.suffix == ".log":
                    info["log_count"] += 1
                    
            except:
                continue
    
    return {
        "total_size_mb": info["total_size_bytes"] / (1024 * 1024),
        **info
    }


# ============================================================================
# MAIN ENTRY POINT PER SCRIPT MANUALE
# ============================================================================

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="ExemplaLabEdu - Utility Tasks")
    parser.add_argument("--backup", action="store_true", help="Esegui backup manuale")
    parser.add_argument("--cleanup-logs", type=int, nargs="?", default=30, 
                       help="Elimina log più vecchi di N giorni (default: 30)")
    parser.add_argument("--health-check", action="store_true", help="Verifica salute sistema")
    parser.add_argument("--info", action="store_true", help="Mostra informazioni sistema")
    
    args = parser.parse_args()
    
    print("=" * 60)
    print("ExemplaLabEdu - Utility Tasks")
    print(f"Versione: {get_system_info().get('app_version', 'unknown')}")
    print("=" * 60)
    
    if args.backup:
        run_daily_backup()
    
    elif args.cleanup_logs is not None:
        deleted = cleanup_old_logs(days=args.cleanup_logs)
        print(f"✓ Cleanup completato: {deleted} file log eliminati")
    
    elif args.health_check:
        health_ok = verify_database_health()
        if health_ok:
            print("✓ Database sano")
        else:
            print("✗ Problemi database - vedi log per dettagli")
    
    elif args.info:
        info = get_system_info()
        storage = get_storage_info()
        
        print("\n📋 Informazioni Sistema:")
        for key, value in info.items():
            if key != "app_version":
                print(f"  {key}: {value}")
        
        print("\n💾 Storage:")
        print(f"  Spazio totale: {storage['total_size_mb']:.2f} MB")
        print(f"  Backup totali: {storage['backup_count']}")
        print(f"  File log: {storage['log_count']}")
    
    else:
        # Default: backup + health check
        run_daily_backup()
        verify_database_health()