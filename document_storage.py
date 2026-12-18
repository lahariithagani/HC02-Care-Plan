
import hashlib
import uuid
from pathlib import Path

from database import BASE_DIR, get_connection


# Store documents in a private folder inside the project.
# Do not place this folder inside Streamlit's public/static directory.
DOCUMENT_DIR = BASE_DIR / "data" / "private_verification_documents"

MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB

ALLOWED_DOCUMENTS = {
    "hospital": {
        "hospital_registration",
        "hospital_certificate",
    },
    "clinician": {
        "qualification_certificate",
        "medical_registration_certificate",
    },
}

ALLOWED_SIGNATURES = {
    ".pdf": b"%PDF-",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".png": b"\x89PNG\r\n\x1a\n",
}


def validate_document(filename, file_data):
    """Validate file extension, size, and basic file signature."""

    extension = Path(filename).suffix.lower()

    if extension not in ALLOWED_SIGNATURES:
        raise ValueError("Only PDF, JPG, and PNG files are allowed.")

    if not file_data:
        raise ValueError("The uploaded document is empty.")

    if len(file_data) > MAX_FILE_SIZE:
        raise ValueError("Document size must not exceed 5 MB.")

    expected_signature = ALLOWED_SIGNATURES[extension]

    if not file_data.startswith(expected_signature):
        raise ValueError("The file content does not match its extension.")

    return extension


def store_verification_document(
    applicant_type,
    applicant_id,
    document_type,
    uploaded_file,
):
    """
    Store a verification document and save its metadata.

    uploaded_file must provide Streamlit UploadedFile-style
    name and getvalue() attributes.
    """

    if applicant_type not in ALLOWED_DOCUMENTS:
        raise ValueError("Invalid applicant type.")

    if document_type not in ALLOWED_DOCUMENTS[applicant_type]:
        raise ValueError("Invalid document type.")

    if not isinstance(applicant_id, int) or applicant_id <= 0:
        raise ValueError("Invalid applicant ID.")

    original_filename = Path(uploaded_file.name).name
    file_data = uploaded_file.getvalue()

    extension = validate_document(original_filename, file_data)

    file_hash = hashlib.sha256(file_data).hexdigest()

    DOCUMENT_DIR.mkdir(parents=True, exist_ok=True)

    # Random filename prevents filename collisions and path traversal.
    stored_filename = f"{uuid.uuid4().hex}{extension}"
    storage_path = DOCUMENT_DIR / stored_filename

    with get_connection() as connection:

        # Confirm that the applicant exists.
        if applicant_type == "hospital":
            applicant = connection.execute(
                """
                SELECT hospital_id
                FROM hospitals
                WHERE hospital_id = ?
                """,
                (applicant_id,),
            ).fetchone()
        else:
            applicant = connection.execute(
                """
                SELECT clinician_id
                FROM clinicians
                WHERE clinician_id = ?
                """,
                (applicant_id,),
            ).fetchone()

        if not applicant:
            raise ValueError("Applicant does not exist.")

        # Do not accept new documents after a verification decision.
        if applicant_type == "hospital":
            status_query = """
                SELECT verification_status
                FROM hospitals WHERE hospital_id = ?
            """
        else:
            status_query = """
                SELECT verification_status
                FROM clinicians WHERE clinician_id = ?
            """

        status = connection.execute(
            status_query, (applicant_id,)
        ).fetchone()

        if status["verification_status"] != "pending":
            raise ValueError(
                "Documents can only be uploaded while verification is pending."
            )

        # Create the file exclusively, avoiding accidental overwrite.
        with storage_path.open("xb") as document:
            document.write(file_data)

        try:
            cursor = connection.execute(
                """
                INSERT INTO verification_documents (
                    applicant_type,
                    applicant_id,
                    document_type,
                    original_filename,
                    storage_path,
                    file_hash
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    applicant_type,
                    applicant_id,
                    document_type,
                    original_filename,
                    str(storage_path.relative_to(BASE_DIR)),
                    file_hash,
                ),
            )

            return cursor.lastrowid

        except Exception:
            # Remove the stored file if its database record fails.
            storage_path.unlink(missing_ok=True)
            raise


def get_applicant_documents(
    applicant_type,
    applicant_id,
    admin_user_id,
):
    """Retrieve document metadata for an active Central Admin."""

    if applicant_type not in ALLOWED_DOCUMENTS:
        raise ValueError("Invalid applicant type.")

    with get_connection() as connection:
        admin = connection.execute(
            """
            SELECT user_id
            FROM users
            WHERE user_id = ?
              AND role = 'carebridge_admin'
              AND account_status = 'active'
            """,
            (admin_user_id,),
        ).fetchone()

        if not admin:
            raise PermissionError("Administrator access required.")

        documents = connection.execute(
            """
            SELECT *
            FROM verification_documents
            WHERE applicant_type = ?
              AND applicant_id = ?
            ORDER BY uploaded_at DESC
            """,
            (applicant_type, applicant_id),
        ).fetchall()

        return [dict(row) for row in documents]

def review_verification_document(
    document_id,
    admin_user_id,
    decision,
    notes="",
):
    """Allow an active Central Admin to review a submitted document."""

    if decision not in ("accepted", "rejected"):
        raise ValueError("Decision must be accepted or rejected.")

    with get_connection() as connection:
        admin = connection.execute(
            """
            SELECT user_id
            FROM users
            WHERE user_id = ?
              AND role = 'carebridge_admin'
              AND account_status = 'active'
            """,
            (admin_user_id,),
        ).fetchone()

        if not admin:
            raise PermissionError("Active administrator access required.")

        document = connection.execute(
            """
            SELECT *
            FROM verification_documents
            WHERE document_id = ?
            """,
            (document_id,),
        ).fetchone()

        if not document:
            raise ValueError("Document not found.")

        if document["review_status"] != "pending":
            raise ValueError("Document has already been reviewed.")

        connection.execute(
            """
            UPDATE verification_documents
            SET review_status = ?,
                review_notes = ?,
                reviewed_by = ?,
                reviewed_at = CURRENT_TIMESTAMP
            WHERE document_id = ?
            """,
            (decision, notes.strip(), admin_user_id, document_id),
        )

        connection.execute(
            """
            INSERT INTO audit_logs (
                user_id, action, entity_type, entity_id
            )
            VALUES (?, ?, 'verification_document', ?)
            """,
            (admin_user_id, decision, document_id),
        )

    return True
