"""
Modulo di Validazione Input per ExemplaLabEdu
Validazioni centralizzate compatibili con SQLite e ZimaOS
"""

import math
import re
from typing import Tuple, Optional, Union
from datetime import datetime


# ============================================================================
# VALIDAZIONE NUMERI (esistente)
# ============================================================================

def parse_finite_number(value: Union[str, float], label="Valore", minimum=None, maximum=None):
    """Parse localized numbers and reject NaN, infinity and out-of-range values."""
    try:
        normalized = str(value if value is not None else "0").strip().replace(",", ".")
        if not normalized:
            normalized = "0"
        number = float(normalized)
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"{label}: inserisci un valore numerico valido.")
    
    if not math.isfinite(number):
        raise ValueError(f"{label}: il valore deve essere un numero finito.")
    
    if minimum is not None and number < minimum:
        raise ValueError(f"{label}: il valore minimo consentito è {minimum:g}.")
    
    if maximum is not None and number > maximum:
        raise ValueError(f"{label}: il valore massimo consentito è {maximum:g}.")
    
    return round(number, 2)


# ============================================================================
# VALIDAZIONE EMAIL
# ============================================================================

def validate_email(email: str) -> Tuple[bool, str]:
    """
    Valida formato email.
    Restituisce (successo, messaggio_di_errore).
    """
    if not email or not isinstance(email, str):
        return False, "Email obbligatoria"
    
    email = email.strip()
    if len(email) < 5:
        return False, "Email troppo breve"
    
    # Pattern email (permisivo ma sicuro)
    pattern = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}$"
    
    if not re.match(pattern, email):
        return False, "Formato email non valido"
    
    # Controllo dominio comune (opzionale)
    domain = email.split('@')[1].lower()
    common_domains = ['gmail.com', 'yahoo.com', 'libero.it', 'virgilio.it', 'tiscali.it']
    
    if domain not in common_domains:
        return True, ""  # Accettiamo tutti i domini
    
    return True, ""


# ============================================================================
# VALIDAZIONE DATA
# ============================================================================

def validate_date(date_str: str) -> Tuple[bool, str]:
    """
    Valida data nel formato YYYY-MM-DD.
    Restituisce (successo, messaggio_di_errore).
    """
    if not date_str or not isinstance(date_str, str):
        return False, "Data obbligatoria"
    
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
        return True, ""
    except ValueError:
        return False, "Formato data non valido (YYYY-MM-DD)"


def validate_date_range(start_date: str, end_date: str) -> Tuple[bool, str]:
    """
    Valida che end_date sia dopo start_date.
    Restituisce (successo, messaggio_di_errore).
    """
    if not validate_date(start_date)[0]:
        return False, "Data inizio non valida"
    
    if not validate_date(end_date)[0]:
        return False, "Data fine non valida"
    
    start = datetime.strptime(start_date, "%Y-%m-%d")
    end = datetime.strptime(end_date, "%Y-%m-%d")
    
    if end <= start:
        return False, "La data finale deve essere successiva alla data iniziale"
    
    return True, ""


def validate_birth_date(birth_date: str) -> Tuple[bool, str]:
    """
    Valida data di nascita (deve essere nel passato).
    Restituisce (successo, messaggio_di_errore).
    """
    if not validate_date(birth_date)[0]:
        return False, "Data di nascita non valida"
    
    birth = datetime.strptime(birth_date, "%Y-%m-%d")
    today = datetime.now().date()
    
    if birth > today:
        return False, "La data di nascita deve essere nel passato"
    
    # Controllo età minima (es. 18 anni)
    age = (today - birth).days // 365
    
    if age < 18:
        return False, "L'utente deve avere almeno 18 anni"
    
    return True, ""


# ============================================================================
# VALIDAZIONE TELEFONO
# ============================================================================

def validate_phone(phone: str) -> Tuple[bool, str]:
    """
    Valida numero di telefono (minimo 10 cifre).
    Restituisce (successo, messaggio_di_errore).
    """
    if not phone or not isinstance(phone, str):
        return False, "Telefono obbligatorio"
    
    # Rimuovi caratteri non numerici tranne +
    cleaned = re.sub(r'[^\d+]', '', phone)
    
    if len(cleaned) < 10:
        return False, "Numero di telefono troppo breve (minimo 10 cifre)"
    
    # Deve iniziare con opzionale + o essere solo numeri
    if not re.match(r'^[\+\d]{10,}$', cleaned):
        return False, "Formato numero non valido"
    
    return True, ""


# ============================================================================
# VALIDAZIONE PERCENTUALE
# ============================================================================

def validate_percentage(value: str) -> Tuple[bool, str]:
    """
    Valida percentuale (0-100).
    Restituisce (successo, messaggio_di_errore).
    """
    try:
        val = float(str(value).strip().replace(",", "."))
        
        if not 0 <= val <= 100:
            return False, "Percentuale deve essere tra 0 e 100"
        
        return True, ""
    except (ValueError, TypeError):
        return False, "Valore non valido per percentuale"


# ============================================================================
# VALIDAZIONE PASSWORD
# ============================================================================

def validate_password_strength(password: str) -> Tuple[bool, str]:
    """
    Valida complessità password.
    Restituisce (successo, messaggio_di_errore).
    """
    
    # Lunghezza minima
    if len(password) < 12:
        return False, "Password deve avere almeno 12 caratteri"
    
    # Caratteri maiuscole
    if not any(c.isupper() for c in password):
        return False, "Deve contenere almeno una lettera maiuscola"
    
    # Caratteri minuscole
    if not any(c.islower() for c in password):
        return False, "Deve contenere almeno una lettera minuscola"
    
    # Numeri
    if not any(c.isdigit() for c in password):
        return False, "Deve contenere almeno un numero"
    
    # Caratteri speciali
    special_chars = r'[!@#$%^&*(),.?":{}|<>_\-\+=\[\]\\\'`~]'
    if not re.search(special_chars, password):
        return False, "Deve contenere almeno un carattere speciale (!@#$%^&*)"
    
    # Niente sequenze comuni
    common_patterns = ['123456', 'password', 'admin', 'qwerty']
    if any(pattern in password.lower() for pattern in common_patterns):
        return False, "Password troppo comune"
    
    return True, ""


def validate_password_confirmation(password: str, confirm: str) -> Tuple[bool, str]:
    """Verifica che password e conferma coincidano"""
    if password != confirm:
        return False, "Le password non corrispondono"
    return True, ""


# ============================================================================
# VALIDAZIONE CODICE FISCALE
# ============================================================================

def validate_tax_code(tax_code: str) -> Tuple[bool, str]:
    """
    Valida Codice Fiscale italiano (formato base).
    Restituisce (successo, messaggio_di_errore).
    Nota: non valida l'algoritmo di controllo completo.
    """
    if not tax_code or len(tax_code) != 16:
        return False, "Codice fiscale deve avere 16 caratteri"
    
    # Solo lettere e numeri (almeno la prima lettera maiuscola)
    if not re.match(r'^[A-Z][A-Za-z0-9]{15}$', tax_code):
        return False, "Formato codice fiscale non valido"
    
    return True, ""


# ============================================================================
# VALIDAZIONE URL
# ============================================================================

def validate_url(url: str) -> Tuple[bool, str]:
    """
    Valida formato URL.
    Restituisce (successo, messaggio_di_errore).
    """
    if not url or not isinstance(url, str):
        return False, "URL obbligatorio"
    
    pattern = r'^https?://[^\s/$.?#].[^\s]*$'
    
    if re.match(pattern, url):
        return True, ""
    
    return False, "Formato URL non valido"


# ============================================================================
# VALIDAZIONE CODICE POSTALE
# ============================================================================

def validate_postal_code(postal_code: str) -> Tuple[bool, str]:
    """
    Valida codice postale italiano (5 cifre).
    Restituisce (successo, messaggio_di_errore).
    """
    if not postal_code or len(postal_code) != 5:
        return False, "Codice postale deve avere 5 cifre"
    
    if not re.match(r'^\d{5}$', postal_code):
        return False, "Formato codice postale non valido"
    
    return True, ""


# ============================================================================
# VALIDAZIONE DATA ORE (DATETIME)
# ============================================================================

def validate_datetime(datetime_str: str) -> Tuple[bool, str]:
    """
    Valida datetime nel formato YYYY-MM-DD HH:MM.
    Restituisce (successo, messaggio_di_errore).
    """
    if not datetime_str or not isinstance(datetime_str, str):
        return False, "Data/ora obbligatoria"
    
    try:
        datetime.strptime(datetime_str, "%Y-%m-%d %H:%M")
        return True, ""
    except ValueError:
        return False, "Formato data/ora non valido (YYYY-MM-DD HH:MM)"


# ============================================================================
# VALIDAZIONE DURATA (MINUTI/ORE)
# ============================================================================

def validate_duration(duration_str: str, unit="minuti") -> Tuple[bool, str]:
    """
    Valida durata in minuti o ore.
    Restituisce (successo, messaggio_di_errore).
    """
    try:
        val = float(str(duration_str).strip().replace(",", "."))
        
        if val <= 0:
            return False, f"Durata deve essere maggiore di zero"
        
        # Limiti ragionevoli
        max_minutes = 480  # 8 ore
        max_hours = 24
        
        if unit == "minuti" and val > max_minutes:
            return False, f"Durata massima {max_minutes} minuti ({max_minutes/60:.1f} ore)"
        
        if unit == "ore" and val > max_hours:
            return False, f"Durata massima {max_hours} ore"
        
        return True, ""
    except (ValueError, TypeError):
        return False, f"Durata non valida ({unit})"


# ============================================================================
# VALIDAZIONE CODICE CORSO / IDENTIFICATORI
# ============================================================================

def validate_course_code(code: str) -> Tuple[bool, str]:
    """
    Valida codice corso (formato: ABC123 o simile).
    Restituisce (successo, messaggio_di_errore).
    """
    if not code or len(code) < 4:
        return False, "Codice corso troppo breve"
    
    # Pattern: lettere + numeri misti
    if not re.match(r'^[A-Z]{2,3}[0-9]{1,3}$', code):
        return False, "Formato codice corso non valido (es. ABC123)"
    
    return True, ""


# ============================================================================
# VALIDAZIONE NOME / COGNOME
# ============================================================================

def validate_name(name: str) -> Tuple[bool, str]:
    """
    Valida nome o cognome (almeno 2 caratteri).
    Restituisce (successo, messaggio_di_errore).
    """
    if not name or len(name.strip()) < 2:
        return False, "Nome/Cognome troppo breve"
    
    # Solo lettere e accenti italiani
    pattern = r'^[A-Za-zÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖØÙÚÜÝàáâãäåçèéêëìíîïñòóôõöøùúüý\s]+$'
    
    if not re.match(pattern, name.strip()):
        return False, "Nome/Cognome contiene caratteri non validi"
    
    return True, ""


# ============================================================================
# VALIDAZIONE CHECKBOX / BOOLEANO
# ============================================================================

def validate_boolean(value: str) -> Tuple[bool, str]:
    """
    Valida valore booleano (sì/no, vero/falso).
    Restituisce (successo, messaggio_di_errore).
    """
    valid_values = ['si', 'no', 'vero', 'falso', 'true', 'false', '1', '0']
    
    if str(value).strip().lower() in valid_values:
        return True, ""
    
    return False, "Valore non valido (deve essere Sì/No o Vero/Falso)"


# ============================================================================
# VALIDAZIONE FILE UPLOAD
# ============================================================================

def validate_file_extension(filename: str) -> Tuple[bool, str]:
    """
    Valida estensione file consentita.
    Restituisce (successo, messaggio_di_errore).
    """
    allowed_extensions = ['.pdf', '.docx', '.xlsx', '.png', '.jpg', '.jpeg']
    
    if not filename:
        return False, "Nome file obbligatorio"
    
    ext = Path(filename).suffix.lower()
    
    if ext in allowed_extensions:
        return True, ""
    
    return False, f"Estensione non consentita. Ammesse: {', '.join(allowed_extensions)}"


def validate_file_size(size_bytes: int) -> Tuple[bool, str]:
    """
    Valida dimensione file (max 10MB).
    Restituisce (successo, messaggio_di_errore).
    """
    max_size = 10 * 1024 * 1024  # 10 MB
    
    if size_bytes > max_size:
        return False, f"File troppo grande. Massimo {max_size // (1024*1024)}MB"
    
    return True, ""


# ============================================================================
# VALIDAZIONE COMPLESSA (MULTIPLE RULES)
# ============================================================================

def validate_student_data(student: dict) -> list:
    """
    Valida tutti i campi di un oggetto studente.
    Restituisce lista di errori.
    """
    errors = []
    
    # Nome e cognome
    if 'first_name' in student and not validate_name(student['first_name'])[0]:
        errors.append("Nome non valido")
    
    if 'last_name' in student and not validate_name(student['last_name'])[0]:
        errors.append("Cognome non valido")
    
    # Email
    if 'email' in student:
        success, msg = validate_email(student['email'])
        if not success:
            errors.append(msg)
    
    # Data di nascita
    if 'birth_date' in student:
        success, msg = validate_birth_date(student['birth_date'])
        if not success:
            errors.append(msg)
    
    # Telefono (opzionale)
    if 'phone' in student and not validate_phone(student['phone'])[0]:
        errors.append("Telefono non valido")
    
    return errors


def validate_course_data(course: dict) -> list:
    """
    Valida tutti i campi di un oggetto corso.
    Restituisce lista di errori.
    """
    errors = []
    
    # Codice corso
    if 'code' in course and not validate_course_code(course['code'])[0]:
        errors.append("Codice corso non valido")
    
    # Titolo
    if 'title' in course:
        if len(str(course['title']).strip()) < 3:
            errors.append("Titolo troppo breve")
    
    # Data inizio/fine
    if 'start_date' in course and not validate_date(course['start_date'])[0]:
        errors.append("Data inizio non valida")
    
    if 'end_date' in course and not validate_date_range(course['start_date'], course['end_date'])[0]:
        errors.append("Data fine deve essere successiva all'inizio")
    
    # Budget (opzionale)
    if 'budget' in course:
        try:
            float(str(course['budget']).replace(",", "."))
        except ValueError:
            errors.append("Budget non valido")
    
    return errors


# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def sanitize_string(value: str, max_length: int = 255) -> str:
    """
    Pulisce stringa da caratteri pericolosi.
    """
    if not value or not isinstance(value, str):
        return ""
    
    # Rimuove caratteri non stampabili
    sanitized = ''.join(c for c in value if ord(c) < 128 and c.isprintable())
    
    # Tronca se troppo lunga
    return sanitized[:max_length]


def normalize_email(email: str) -> str:
    """Normalizza email (rimuove spazi, lowercase)"""
    if not email:
        return ""
    return email.strip().lower()


# ============================================================================
# ERROR HANDLING HELPERS
# ============================================================================

class ValidationError(Exception):
    """Eccezione per errori di validazione"""
    def __init__(self, message: str, field: str = None):
        self.message = message
        self.field = field
        super().__init__(message)


def raise_validation_error(errors: list):
    """Lancia eccezione con lista di errori"""
    if not errors:
        return
    
    error_msg = "; ".join(errors)
    raise ValidationError(error_msg, "multiple_fields")