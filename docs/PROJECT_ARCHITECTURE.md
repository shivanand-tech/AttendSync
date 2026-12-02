# AttendSync — Project Architecture (Phase 3)

## 1. System Overview

AttendSync is architected as a modular, scalable Django web application. It enforces strict separation of concerns across accounts, academic entities, attendance records, benefit workflows, document verification, and security auditing.

```mermaid
graph TD
    User["Client Browser"] --> Router["Unified URL Router"]
    Router --> Auth["Authentication & Session Middleware"]
    Auth --> RateLimit["Rate Limiter & Brute-Force Check"]
    RateLimit --> RBAC["RBAC Permission Gate"]
    RBAC --> CoreApp["Core App (Departments, Audit)"]
    RBAC --> AccountsApp["Accounts App (Custom User, Admin CRUD)"]
    RBAC --> AcademicApp["Academic App (Students, Faculty, Subjects, Sections, Assignments, Excel Import)"]
    RBAC --> AttendanceApp["Attendance App (Sessions, Records, Policies, Calculator Service, Reports)"]
    AttendanceApp --> Audit["Tamper-Evident Audit Service"]
    AccountsApp --> Audit
    AcademicApp --> Audit
    CoreApp --> Audit
    Audit --> DB[(SQLite / PostgreSQL)]
```

---

## 2. Django Apps Breakdown

### `accounts` App
- Custom User Model (`User`) with roles (`STUDENT`, `LECTURER`, `EVENT_COORDINATOR`, `HOD`, `ADMIN`).
- Rate limiting and brute-force defenses (5 failed attempts locks for 15 minutes).
- Administrative user accounts management and password reset.

### `core` App
- Department Model (`Department`) for single and multi-department scaling.
- Audit Logging Model (`AuditLog`) and central service `log_audit()`.
- Top-level dashboard routers and error pages.

### `academic` App
- **ClassSection**: Cohort model with department, semester, section letter, academic year.
- **StudentProfile**: Comprehensive student record linked to portal user, USN, department, class section, and enrollment status.
- **LecturerProfile**: Faculty record linked to portal user, employee Faculty ID, department, designation, and active courses count.
- **Subject**: Course catalog with code, name, credits, semester, department.
- **SubjectAssignment**: Lecturer-to-subject allocation per class section with semester matching validation.
- **ImportBatch**: Excel batch import metadata, total rows, success count, failure summary.
- **ExcelImportService**: OpenPyXL-powered import engine supporting template generation, sanitization, validation, in-sheet duplicate detection, and atomic commit.

### `benefits` App (Phase 4)
- **BenefitCategory**: Configurable institutional benefit categories with working-day deadlines and verification flags.
- **BenefitTicket**: Server-side auto-generated ticket system (`ATD-YYYY-NNNNN`) with status state machine.
- **TicketDocument**: Versioned evidence files (.pdf, .png, .jpg) preserving historical proofs across clarification rounds.
- **TicketTimeline**: Append-only audit trail logging all lifecycle transitions.
- **AttendanceAdjustment**: Automatic non-destructive attendance credit applied upon HOD approval.

### `events` App (Phase 5)
- **Event**: Authoritative event model tracking code, name, category, organizer, institution, dates, location, eligible departments/semesters, planned schedules, and approval status.
- **EventImportBatch**: Tracks uploaded participant files (PDF, Excel, CSV), SHA-256 hash, extraction metrics, column mapping, and coordinator certification.
- **EventParticipant**: Authoritative participant record matched by USN against `StudentProfile`, tracking source roster, match status, and verification state.
- **PyMuPDF Parser**: Digital text and table extraction from PDF rosters with scanned document detection.
- **OpenPyXL & CSV Parser**: Sandbox pure-data extraction with formula injection defense (`=`, `+`, `-`, `@`).
- **Student Matching Engine**: Prioritizes USN matching over secondary names; never guesses or matches uncertain students based on name alone.
- **Ticket Linkage**: Automatic pre-verification of student benefit tickets against certified event participant rosters.

---

## 3. Database Schema Overview

```mermaid
erDiagram
    DEPARTMENT ||--o{ USER : "employs / enrolls"
    DEPARTMENT ||--o{ CLASS_SECTION : "hosts"
    DEPARTMENT ||--o{ SUBJECT : "offers"
    DEPARTMENT ||--o{ STUDENT_PROFILE : "registers"
    DEPARTMENT ||--o{ LECTURER_PROFILE : "appoints"
    DEPARTMENT ||--o| ATTENDANCE_POLICY : "configures"
    
    CLASS_SECTION ||--o{ STUDENT_PROFILE : "groups"
    CLASS_SECTION ||--o{ SUBJECT_ASSIGNMENT : "schedules"
    CLASS_SECTION ||--o{ CLASS_SESSION : "conducts"
    
    SUBJECT ||--o{ SUBJECT_ASSIGNMENT : "is taught in"
    SUBJECT ||--o{ CLASS_SESSION : "session of"
    
    LECTURER_PROFILE ||--o{ SUBJECT_ASSIGNMENT : "teaches"
    LECTURER_PROFILE ||--o{ CLASS_SESSION : "instructs"
    
    USER ||--o| STUDENT_PROFILE : "authenticates"
    USER ||--o| LECTURER_PROFILE : "authenticates"
    USER ||--o{ AUDIT_LOG : "initiates"
    USER ||--o{ IMPORT_BATCH : "uploads"
    
    CLASS_SESSION ||--o{ ATTENDANCE_RECORD : "contains"
    STUDENT_PROFILE ||--o{ ATTENDANCE_RECORD : "recorded in"
    
    ATTENDANCE_RECORD ||--o{ ATTENDANCE_CORRECTION_REQUEST : "under review"
    ATTENDANCE_RECORD ||--o{ ATTENDANCE_EDIT_LOG : "edit history"
```
