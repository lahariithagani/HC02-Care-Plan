
import hashlib
import hmac
import secrets
import sqlite3
from pathlib import Path

# Store the database inside the project's data folder.
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "carebridge.db"


def get_connection():
    """Create a database connection with foreign-key support."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    return connection


def hash_password(password):
    """Securely hash a password using PBKDF2."""
    if not password or len(password) < 8:
        raise ValueError("Password must contain at least 8 characters.")

    salt = secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        310000,
    )

    return f"{salt.hex()}:{password_hash.hex()}"


def verify_password(password, stored_hash):
    """Check a password against its stored hash."""
    try:
        salt_hex, hash_hex = stored_hash.split(":")
        salt = bytes.fromhex(salt_hex)
        expected_hash = bytes.fromhex(hash_hex)

        actual_hash = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            310000,
        )

        return hmac.compare_digest(actual_hash, expected_hash)

    except (ValueError, TypeError):
        return False


def init_db():
    """Create all CareBridge database tables."""

    schema = """
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK (
            role IN ('hospital_admin', 'clinician', 'carebridge_admin')
        ),
        account_status TEXT NOT NULL DEFAULT 'pending'
            CHECK (account_status IN ('pending', 'active', 'suspended')),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS hospitals (
        hospital_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL UNIQUE,
        hospital_name TEXT NOT NULL,
        registration_number TEXT NOT NULL UNIQUE,
        address TEXT NOT NULL,
        contact_number TEXT NOT NULL,
        verification_status TEXT NOT NULL DEFAULT 'pending'
            CHECK (verification_status IN ('pending', 'approved', 'rejected')),
        verification_notes TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(user_id)
    );

    CREATE TABLE IF NOT EXISTS clinicians (
        clinician_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL UNIQUE,
        full_name TEXT NOT NULL,
        qualification TEXT NOT NULL,
        medical_registration_number TEXT NOT NULL UNIQUE,
        state_medical_council TEXT NOT NULL,
        verification_status TEXT NOT NULL DEFAULT 'pending'
            CHECK (verification_status IN ('pending', 'approved', 'rejected')),
        verification_notes TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(user_id)
    );

    CREATE TABLE IF NOT EXISTS patients (
        patient_id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_name TEXT,
        age INTEGER,
        sex TEXT,
        hospital_name TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS patient_sessions (
        session_id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id INTEGER NOT NULL,
        session_token_hash TEXT NOT NULL UNIQUE,
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (patient_id) REFERENCES patients(patient_id)
            ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS care_plans (
        care_plan_id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id INTEGER NOT NULL,
        hospital_id INTEGER,
        care_plan_json TEXT NOT NULL,
        language TEXT NOT NULL DEFAULT 'en',
        status TEXT NOT NULL DEFAULT 'pending_clinician_review'
            CHECK (status IN (
                'ai_generated',
                'pending_clinician_review',
                'clinician_approved',
                'rejected'
            )),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        approved_at TEXT,
        approved_by INTEGER,
        FOREIGN KEY (patient_id) REFERENCES patients(patient_id),
        FOREIGN KEY (hospital_id) REFERENCES hospitals(hospital_id),
        FOREIGN KEY (approved_by) REFERENCES clinicians(clinician_id)
    );

    CREATE TABLE IF NOT EXISTS case_assignments (
        assignment_id INTEGER PRIMARY KEY AUTOINCREMENT,
        care_plan_id INTEGER NOT NULL,
        clinician_id INTEGER NOT NULL,
        assigned_by INTEGER NOT NULL,
        assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (care_plan_id, clinician_id),
        FOREIGN KEY (care_plan_id) REFERENCES care_plans(care_plan_id),
        FOREIGN KEY (clinician_id) REFERENCES clinicians(clinician_id),
        FOREIGN KEY (assigned_by) REFERENCES users(user_id)
    );

    CREATE TABLE IF NOT EXISTS appointments (
        appointment_id INTEGER PRIMARY KEY AUTOINCREMENT,
        care_plan_id INTEGER NOT NULL,
        clinician_id INTEGER NOT NULL,
        appointment_date TEXT NOT NULL,
        appointment_time TEXT NOT NULL,
        purpose TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending_confirmation'
            CHECK (status IN (
                'pending_confirmation',
                'confirmed',
                'rescheduled',
                'cancelled',
                'completed'
            )),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT,
        FOREIGN KEY (care_plan_id) REFERENCES care_plans(care_plan_id),
        FOREIGN KEY (clinician_id) REFERENCES clinicians(clinician_id)
    );

    CREATE TABLE IF NOT EXISTS notifications (
        notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id INTEGER NOT NULL,
        notification_type TEXT NOT NULL,
        message TEXT NOT NULL,
        is_read INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (patient_id) REFERENCES patients(patient_id)
    );

    CREATE TABLE IF NOT EXISTS audit_logs (
        log_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        action TEXT NOT NULL,
        entity_type TEXT NOT NULL,
        entity_id INTEGER,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(user_id)
    );

    CREATE TABLE IF NOT EXISTS verification_documents (
        document_id INTEGER PRIMARY KEY AUTOINCREMENT,
        applicant_type TEXT NOT NULL CHECK (
            applicant_type IN ('hospital', 'clinician')
        ),
        applicant_id INTEGER NOT NULL,
        document_type TEXT NOT NULL,
        original_filename TEXT NOT NULL,
        storage_path TEXT NOT NULL,
        file_hash TEXT NOT NULL,
        review_status TEXT NOT NULL DEFAULT 'pending'
            CHECK (review_status IN (
                'pending', 'accepted', 'rejected'
            )),
        review_notes TEXT,
        reviewed_by INTEGER,
        uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        reviewed_at TEXT,
        FOREIGN KEY (reviewed_by) REFERENCES users(user_id)
    );

    CREATE INDEX IF NOT EXISTS idx_verification_documents
        ON verification_documents(
            applicant_type, applicant_id, review_status
        );


    CREATE INDEX IF NOT EXISTS idx_care_plans_patient
        ON care_plans(patient_id);

    CREATE INDEX IF NOT EXISTS idx_assignments_clinician
        ON case_assignments(clinician_id);

    CREATE INDEX IF NOT EXISTS idx_appointments_date_status
        ON appointments(appointment_date, status);

    CREATE INDEX IF NOT EXISTS idx_notifications_patient
        ON notifications(patient_id);
    """

    with get_connection() as connection:
        connection.executescript(schema)


if __name__ == "__main__":
    init_db()
    print("CareBridge database initialized successfully.")
    print(f"Database location: {DB_PATH}")
    
def register_hospital(
    email,
    password,
    hospital_name,
    registration_number,
    address,
    contact_number,
):
    """Register a hospital with pending verification."""

    email = email.strip().lower()

    if not all([
        email, hospital_name, registration_number,
        address, contact_number
    ]):
        raise ValueError("Please fill in all hospital details.")

    password_hash = hash_password(password)

    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO users (email, password_hash, role, account_status)
            VALUES (?, ?, 'hospital_admin', 'pending')
            """,
            (email, password_hash),
        )

        user_id = cursor.lastrowid

        cursor = connection.execute(
            """
            INSERT INTO hospitals (
                user_id, hospital_name, registration_number,
                address, contact_number
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                user_id,
                hospital_name.strip(),
                registration_number.strip(),
                address.strip(),
                contact_number.strip(),
            ),
        )

        return cursor.lastrowid


def register_clinician(
    email,
    password,
    full_name,
    qualification,
    medical_registration_number,
    state_medical_council,
):
    """Register a clinician with pending verification."""

    email = email.strip().lower()

    if not all([
        email, full_name, qualification,
        medical_registration_number, state_medical_council
    ]):
        raise ValueError("Please fill in all clinician details.")

    password_hash = hash_password(password)

    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO users (email, password_hash, role, account_status)
            VALUES (?, ?, 'clinician', 'pending')
            """,
            (email, password_hash),
        )

        user_id = cursor.lastrowid

        cursor = connection.execute(
            """
            INSERT INTO clinicians (
                user_id, full_name, qualification,
                medical_registration_number, state_medical_council
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                user_id,
                full_name.strip(),
                qualification.strip(),
                medical_registration_number.strip(),
                state_medical_council.strip(),
            ),
        )

        return cursor.lastrowid

def authenticate_admin(email, password):
    """Authenticate an active CareBridge administrator."""

    with get_connection() as connection:
        user = connection.execute(
            """
            SELECT * FROM users
            WHERE email = ?
              AND role = 'carebridge_admin'
              AND account_status = 'active'
            """,
            (email.strip().lower(),),
        ).fetchone()

    if not user or not verify_password(password, user["password_hash"]):
        return None

    admin_data = dict(user)
    admin_data.pop("password_hash", None)
    return admin_data


def get_pending_applications():
    """Retrieve hospital and clinician applications awaiting review."""

    with get_connection() as connection:
        hospitals = connection.execute(
            """
            SELECT h.*, u.email
            FROM hospitals h
            JOIN users u ON h.user_id = u.user_id
            WHERE h.verification_status = 'pending'
            ORDER BY h.created_at
            """
        ).fetchall()

        clinicians = connection.execute(
            """
            SELECT c.*, u.email
            FROM clinicians c
            JOIN users u ON c.user_id = u.user_id
            WHERE c.verification_status = 'pending'
            ORDER BY c.created_at
            """
        ).fetchall()

    return {
        "hospitals": [dict(row) for row in hospitals],
        "clinicians": [dict(row) for row in clinicians],
    }


def review_application(
    admin_user_id,
    application_type,
    application_id,
    decision,
    notes="",
):
    """Approve or reject a hospital or clinician application."""

    if application_type not in ("hospital", "clinician"):
        raise ValueError("Invalid application type.")

    if decision not in ("approved", "rejected"):
        raise ValueError("Decision must be approved or rejected.")

    table = (
        "hospitals"
        if application_type == "hospital"
        else "clinicians"
    )
    id_column = (
        "hospital_id"
        if application_type == "hospital"
        else "clinician_id"
    )

    with get_connection() as connection:
        admin = connection.execute(
            """
            SELECT user_id FROM users
            WHERE user_id = ?
              AND role = 'carebridge_admin'
              AND account_status = 'active'
            """,
            (admin_user_id,),
        ).fetchone()

        if not admin:
            raise PermissionError("Active administrator access required.")

        application = connection.execute(
            f"""
            SELECT user_id, verification_status
            FROM {table}
            WHERE {id_column} = ?
            """,
            (application_id,),
        ).fetchone()

        if not application:
            raise ValueError("Application not found.")

        if application["verification_status"] != "pending":
            raise ValueError("This application has already been reviewed.")
        
        if decision == "approved":
            required_documents = (
                {
                    "hospital_registration",
                    "hospital_certificate",
                }
                if application_type == "hospital"
                else {
                    "qualification_certificate",
                    "medical_registration_certificate",
                }
            )

            accepted_documents = connection.execute(
                """
                SELECT document_type
                FROM verification_documents
                WHERE applicant_type = ?
                  AND applicant_id = ?
                  AND review_status = 'accepted'
                """,
                (application_type, application_id),
            ).fetchall()

            accepted_types = {
                row["document_type"] for row in accepted_documents
            }

            missing_documents = required_documents - accepted_types

            if missing_documents:
                raise ValueError(
                    "Cannot approve application. Missing accepted "
                    "documents: " + ", ".join(sorted(missing_documents))
                )


        connection.execute(
            f"""
            UPDATE {table}
            SET verification_status = ?,
                verification_notes = ?
            WHERE {id_column} = ?
            """,
            (decision, notes.strip(), application_id),
        )

        account_status = (
            "active" if decision == "approved" else "suspended"
        )

        connection.execute(
            """
            UPDATE users
            SET account_status = ?
            WHERE user_id = ?
            """,
            (account_status, application["user_id"]),
        )

        connection.execute(
            """
            INSERT INTO audit_logs (
                user_id, action, entity_type, entity_id
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                admin_user_id,
                decision,
                application_type,
                application_id,
            ),
        )

    return True

def authenticate_clinician(email, password):
    """Allow only Admin-approved clinicians to log in."""
    email = email.strip().lower()

    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT u.user_id, u.password_hash, c.clinician_id,
                   c.full_name
            FROM users u
            JOIN clinicians c ON c.user_id = u.user_id
            WHERE u.email = ?
              AND u.role = 'clinician'
              AND u.account_status = 'active'
              AND c.verification_status = 'approved'
            """,
            (email,),
        ).fetchone()

    if not row or not verify_password(password, row["password_hash"]):
        return None

    return {
        "user_id": row["user_id"],
        "clinician_id": row["clinician_id"],
        "full_name": row["full_name"],
    }


def get_assigned_cases(clinician_id):
    """Return care plans assigned to an approved clinician."""
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT cp.care_plan_id, cp.patient_id,
                   cp.care_plan_json, cp.status, cp.created_at,
                   p.patient_name, p.age, p.sex
            FROM case_assignments ca
            JOIN care_plans cp ON cp.care_plan_id = ca.care_plan_id
            JOIN patients p ON p.patient_id = cp.patient_id
            WHERE ca.clinician_id = ?
            ORDER BY ca.assigned_at DESC
            """,
            (clinician_id,),
        ).fetchall() 
    
def approve_care_plan(clinician_id, care_plan_id):
    """Approve a care plan assigned to this verified clinician."""

    with get_connection() as connection:
        clinician = connection.execute(
            """
            SELECT clinician_id
            FROM clinicians
            WHERE clinician_id = ?
              AND verification_status = 'approved'
            """,
            (clinician_id,),
        ).fetchone()

        if not clinician:
            raise PermissionError("Verified clinician access required.")

        assignment = connection.execute(
            """
            SELECT assignment_id
            FROM case_assignments
            WHERE clinician_id = ? AND care_plan_id = ?
            """,
            (clinician_id, care_plan_id),
        ).fetchone()

        if not assignment:
            raise PermissionError("This care plan is not assigned to you.")

        cursor = connection.execute(
            """
            UPDATE care_plans
            SET status = 'clinician_approved',
                approved_by = ?,
                approved_at = CURRENT_TIMESTAMP
            WHERE care_plan_id = ?
              AND status = 'pending_clinician_review'
            """,
            (clinician_id, care_plan_id),
        )

        if cursor.rowcount != 1:
            raise ValueError("Care plan is not awaiting clinician review.")

        return True
def get_care_plan_status(summary_id):
    """Get clinician approval status for a summary."""
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT cp.status, cp.care_plan_id,
                   cp.approved_at, c.full_name AS clinician_name
            FROM care_plans cp
            LEFT JOIN clinicians c
                ON c.clinician_id = cp.approved_by
            JOIN patients p ON p.patient_id = cp.patient_id
            WHERE p.patient_name IS NOT NULL
            ORDER BY cp.created_at DESC
            LIMIT 1
            """
        ).fetchone()

    return dict(row) if row else None
def save_patient_care_plan(patient_name, age, sex, hospital_name, care_plan):
    """Save an extracted care plan and return its database ID."""
    import json

    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO patients (patient_name, age, sex, hospital_name)
            VALUES (?, ?, ?, ?)
            """,
            (patient_name, age, sex, hospital_name),
        )
        patient_id = cursor.lastrowid

        cursor = connection.execute(
            """
            INSERT INTO care_plans
                (patient_id, care_plan_json, language, status)
            VALUES (?, ?, 'en', 'pending_clinician_review')
            """,
            (patient_id, json.dumps(care_plan, ensure_ascii=False)),
        )

        return cursor.lastrowid


def get_care_plan_status(care_plan_id):
    """Get approval status for one exact care plan."""
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT cp.status, cp.care_plan_id,
                   cp.approved_at, c.full_name AS clinician_name
            FROM care_plans cp
            LEFT JOIN clinicians c
                ON c.clinician_id = cp.approved_by
            WHERE cp.care_plan_id = ?
            """,
            (care_plan_id,),
        ).fetchone()

    return dict(row) if row else None

