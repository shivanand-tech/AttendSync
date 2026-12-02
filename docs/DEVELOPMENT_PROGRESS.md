# AttendSync — Phase Implementation Progress

## Phase 1: Foundation, Login, and Security (COMPLETED)
- Custom user model (`accounts.User`) with roles (`STUDENT`, `LECTURER`, `EVENT_COORDINATOR`, `HOD`, `ADMIN`).
- Pilot `core.Department` model.
- Unified login with brute-force rate-limiting, show/hide password, remember-me.
- Centralized RBAC decorators and 403 Forbidden handler.
- Administrative user management CRUD with self-protection guards.
- Centralized tamper-evident `AuditLog` service.
- Reusable UI design system with bundled Bootstrap 5 and Bootstrap Icons.
- Management command `seed_demo_data`.
- 22 passing automated tests.

---

## Phase 2: Academic Data Management (COMPLETED)
- `ClassSection`: Cohort model managing Department, Semester (1-8), Section ('A', 'B'..), Academic Year.
- `StudentProfile`: USN (unique), Full Name, Email, Phone, Department, Class Section link, Semester, Section, Academic Year, Enrollment Status.
- `LecturerProfile`: Faculty ID (unique), Full Name, Email, Phone, Department, Designation, Active status.
- `Subject`: Subject Code (unique within department), Subject Name, Credits (1-12), Semester (1-8), Department.
- `SubjectAssignment`: Links Lecturer to Subject in a specific ClassSection and Academic Year.
- `ImportBatch`: Comprehensive tracking and audit log of bulk Excel spreadsheet imports.
- Robust Excel Bulk Import Engine (`openpyxl`) with downloadable templates, sanitization, validation, in-sheet duplicate detection, and atomic commit.
- 28 passing automated tests.

---

## Phase 3: Attendance Management Engine (COMPLETED)
- `ClassSession`: Conducted session model tracking Department, Subject, ClassSection, Lecturer, Date, Period number (1-10), SessionType, SessionStatus, and topics covered.
- `AttendanceRecord`: Captures individual student attendance per session.
  - **Strict Physical vs Benefit Separation**: Physical status (`PRESENT`/`ABSENT`) is never destroyed or overwritten by benefit adjustments.
  - Adjustment status tracks `NONE`, `APPROVED_OD`, `EXCUSED_MEDICAL`, with authorizer, timestamp, and audit reason.
- `AttendancePolicy`: Department or college-wide policy model defining 85% requirement and configurable OD/Medical calculation rules (`COUNT_AS_PRESENT`, `EXCLUDE_FROM_DENOMINATOR`, `SEPARATE_ONLY`).
- `AttendanceCorrectionRequest`: Post-submission formal correction workflow requiring HOD authorization.
- `AttendanceEditLog`: Audit log of all post-submission modifications.
- `AttendanceCalculatorService`: Centralized precision math for subject and overall attendance, safe missable margin, classes needed for 85%, and What-If simulator.
- 42 passing automated tests.

---

## Phase 4: Benefit Application and Ticket System (COMPLETED)
- `BenefitCategory`: Configurable categories (Hackathon, Workshop, Medical Absence, Hospitalization, Sports, Symposium) with non-hardcoded working-day deadlines and verification flags.
- `BenefitTicket`: Core ticket model generated server-side with unique format `ATD-YYYY-NNNNN`.
- `TicketDocument`: Versioned multi-file evidence storage (.pdf, .png, .jpg, max 5MB) preventing accidental evidence erasure.
- `TicketTimeline`: Append-only audit trail logging actors, transitions, and notes.
- `AttendanceAdjustment`: Non-destructively credits student attendance upon HOD approval while preserving physical attendance records.
- 60 passing automated tests.

---

## Phase 5: Event Import and Participant Verification (COMPLETED)

### Objectives Completed:
1. **Event Management (`events` App)**:
   - `Event`: Authoritative institutional event model capturing code, name, category, event_type (`HACKATHON`, `WORKSHOP`, `SYMPOSIUM`, `CONFERENCE`, `COMPETITION`, `SPORTS`, `CULTURAL`, `OTHER`), organizer, host institution, start/end dates, location, description, eligible departments/semesters, planned session schedules, approval status, and audit timestamps.
   - Authorized Coordinators, HOD, and Administrators can create, edit, and manage events.

2. **File Extraction & Security Engine**:
   - **PyMuPDF (`pymupdf`) Integration**:
     - Extracts digital text and multi-column participant tables from PDF rosters.
     - **Scanned PDF Detection**: Accurately detects scanned image PDFs without selectable text layer and flags them for OCR.
   - **OpenPyXL (`openpyxl`) Sandbox**:
     - Evaluates spreadsheets in pure data mode (`data_only=True`).
     - **Formula Injection Defense**: Strips and neutralizes formula trigger characters (`=`, `+`, `-`, `@`, `\t`, `\r`) from all cells.
     - Configurable column mapping with intelligent auto-detection of column positions (USN, Name, Role, Dates, Sessions).
   - **CSV Pipeline**: Standardized delimited parsing with formula protection.
   - File size restriction enforced (max 10MB) and private storage path.

3. **Intelligent Student Matching Engine (`matching_service.py`)**:
   - **USN Priority Match**: Strictly matches students by USN against enrolled database records (`StudentProfile`).
   - Names serve strictly as secondary verification.
   - **Matching Status Taxonomy**:
     - `EXACT_MATCH`: USN and student name confirmed.
     - `NAME_MISMATCH`: USN exists, but name in source roster differs significantly.
     - `DUPLICATE_ENTRY`: USN appears multiple times in the import file.
     - `INVALID_USN`: USN format invalid.
     - `MISSING_USN`: Empty USN cell.
     - `STUDENT_NOT_FOUND`: Valid USN format but student not enrolled in database.
     - `UNCERTAIN_MATCH`: Ambiguous candidate records.
   - **Security Invariant**: Never guesses or matches uncertain students based on name alone!

4. **Import Preview & Commit Lifecycle**:
   - `EventImportBatch`: Tracks unique batch ID (`EIB-YYYY-NNNNN`), file hash (SHA-256), file type, row metrics, column mapping, and preview diagnostics.
   - **Interactive Preview Desk**: Shows match status breakdown, allows coordinators to review diagnostics and check override confirmations on valid name discrepancies.
   - **Atomic Commit**: Commits verified rows to `EventParticipant` records with source attribution without duplicate creation.
   - **Batch Certification**: Official coordinator certification workflow declaring roster authenticity under college honor code.

5. **Event Benefit Integration (Phase 4 & 5 Synergy)**:
   - Students can select registered college events when submitting benefit applications (`/benefits/apply/?event_id=<id>`).
   - If the student is on the certified event participant roster:
     - `BenefitTicket` is automatically linked to the `Event` and `EventParticipant`.
     - Automatically flagged as `is_coordinator_verified = True`.
     - Coordinator verification note recorded on the append-only ticket timeline.

6. **Reports & Exports**:
   - Downloadable CSV participant lists (`/events/<id>/export-csv/`).
   - Complete institutional participant import history and SHA-256 audit log (`/events/history/`).
   - Participant roster inspection with quick verification toggles.

7. **Automated Testing Suite**:
   - 9 dedicated unit and integration tests in `events/tests.py`:
     - PDF extraction and scanned PDF detection.
     - Excel parsing and spreadsheet formula injection defense.
     - CSV parsing and header detection.
     - Matching engine states (Exact match, name mismatch, duplicate, invalid, not found).
     - Batch preview creation, preview diagnostics, and atomic commit.
     - Coordinator batch certification.
     - Event benefit auto-linkage and coordinator verification.
     - RBAC security checks (students blocked from coordinator imports).
   - **69 total tests** passing cleanly across all 5 phases.


---

## Phase 6: Medical Document AI and Handwriting OCR (COMPLETED)

### Objectives Completed:
1. **Medical Document Architecture (`medical` App)**:
   - `MedicalDocument`: Evidence-grade model tracking UUID pk, unique server-generated document ID (`MED-YYYY-NNNNN`), linked `BenefitTicket`, student, document type (`PRESCRIPTION`, `MEDICAL_CERTIFICATE`, `DOCTOR_NOTE`, `ADMISSION_LETTER`, `DISCHARGE_SUMMARY`, `LAB_REPORT`, `OTHER`), version sequence, latest flag, file integrity hash (SHA-256), and file size.
   - Private, restricted storage in `private/medical_docs/%Y/%m/` with strict 10MB file size validation and extension validation (`.pdf`, `.png`, `.jpg`, `.jpeg`).
   - Document versioning: Original files are immutable; new uploads for the same ticket automatically increment version (`v1`, `v2`...) and mark previous versions as `is_latest=False`.

2. **Provider-Independent OCR & Handwriting Engine**:
   - `BaseOCRProvider`: Abstract provider contract returning structured `OCRResult`.
   - `MockHandwritingOCRProvider`: Handwriting-capable multimodal OCR simulation with text-layer extraction, clinical heuristics, realistic handwriting modeling, and honest uncertainty tagging.
   - `get_ocr_provider()`: Dynamic factory reading `ATTENDSYNC_OCR_PROVIDER` (graceful fallback if external credentials not configured; zero hardcoded API keys).
   - **Strict Accuracy Invariant**: Never hallucinates or fabricates medical diagnoses, medicines, dosages, doctor names, or dates. Illegible or ambiguous tokens are explicitly tagged with `[Unclear]` markers and field confidence scores. If confidence < 75% or unclear tokens are present, status is set to `LOW_CONFIDENCE`.

3. **Interactive Side-by-Side Review Workspace**:
   - Left Pane: Original scanned evidence viewer with responsive controls: Zoom In (`+`), Zoom Out (`-`), Zoom Reset (`100%`), 90-degree Clockwise Rotation (`Rotate`), and secure raw streaming.
   - Right Pane: Extracted transcription, confidence meters, `[Unclear]` badges, and editable human correction form.
   - Human overrides are saved non-destructively in `reviewer_corrections` (JSON) and `final_transcription_text` without altering raw OCR data.

4. **Typeset Transcription PDF Generator (`pdf_generator.py`)**:
   - Uses PyMuPDF to generate official, clean, readable typeset transcription PDFs.
   - Features a mandatory, prominent regulatory disclaimer: *"AI-assisted transcription — not the original medical document"*.
   - Includes Document ID, Student USN, verification badge, structured clinical fields table, verbatim text with highlighted `[Unclear]` tokens, reviewer audit info, and SHA-256 fingerprint. Never fabricates doctor signatures or seals.

5. **Human Verification Workflow**:
   - Authorized reviewers (assigned Lecturer, department HOD, or Admin) can record verification decisions: `VERIFIED`, `CLARIFICATION_REQUESTED`, or `REJECTED`.
   - Requires mandatory official review remarks for institutional audit.
   - Re-generates typeset PDF with verification stamp and logs status transition to `TicketTimeline`.
   - **Absolute Rule**: AI never automatically approves or rejects attendance benefits.

6. **Medical Privacy & Access Logging (HIPAA/FERPA Aligned)**:
   - `MedicalAccessLog`: Audit log tracking every `VIEW_SCAN`, `VIEW_TRANSCRIPTION`, `EDIT_CORRECTION`, `VERIFY_DOCUMENT`, `DOWNLOAD_PDF`, and `RETRY_OCR` with actor, IP address, user-agent, and timestamp.
   - Strict role-based isolation:
     - Student: View-only access to own medical documents; blocked from other students' records and cannot edit or verify.
     - Event Coordinators: Strictly forbidden (403 Forbidden) from viewing or downloading medical records.
     - Assigned Lecturer / Department Lecturer: Access to students within their department.
     - HOD: Access to students within their department.
     - Admin: Full system oversight.
   - URL privacy: Medical URLs use internal IDs/UUIDs; no medical diagnosis or health data exposed in URLs or notifications.

7. **Automated Testing Suite**:
   - 13 comprehensive unit and integration tests in `medical/tests.py`:
     - Unique document ID sequence generation (`MED-YYYY-NNNNN`).
     - File size validator (>10MB rejection) and file extension enforcement.
     - Document upload and version sequence incrementing (`v1` -> `v2`).
     - Provider-independent handwriting OCR and honest `[Unclear]` uncertainty detection.
     - Graceful failure recovery and manual OCR retry.
     - Typeset PDF generation and disclaimer banner verification.
     - Human correction saving and field override application.
     - Human verification workflow and timeline integration.
     - Medical privacy: student isolation (view-only own, 403 on others).
     - Medical privacy: Event Coordinator strictly blocked (403 Forbidden on review, PDF, and scan).
     - Medical privacy: cross-department lecturer blocked (403 Forbidden).
     - Authorized lecturer and HOD review access.
     - Student blocked from unauthorized edits or verification.
---

## Phase 7: Document Fraud Signals, Integrity and Anti-Tampering (COMPLETED)

### Objectives Completed:
1. **Document Integrity Architecture (`integrity` App)**:
   - `DocumentAnomalyReport`: UUID pk, unique server-generated report ID (`ANM-YYYY-NNNNN`), linked `BenefitTicket`, file metadata, detected anomaly signals (JSON), categorized signal counts (`critical_count`, `warning_count`, `info_count`), risk verification status (`NOT_CHECKED`, `PROCESSING`, `NO_ISSUES_DETECTED`, `NEEDS_REVIEW`, `HIGH_PRIORITY_REVIEW`, `VERIFIED_BY_HUMAN`, `VERIFICATION_FAILED`), reviewer findings, and human review timestamps.
   - `OfficialAccreditationCertificate`: UUID pk, unique server-generated certificate ID (`CERT-YYYY-NNNNN`), cryptographically secure verification code (32-character hexadecimal), linked ticket, student, department, sanitized non-medical claim summary, issuance metadata, cryptographic fingerprint (`sha256_hash`), version counter, `is_latest` boolean, certificate status (`VALID`, `SUPERSEDED`, `REVOKED`), and revocation tracking (reason, authorizer, timestamp).
   - `IntegrityAuditLog`: Tamper-evident, append-only log with UUID pk, timestamp, actor, action, target model/ID, IP address, user agent, reason, and structured metadata. Overridden `save()` and `delete()` methods permanently reject updates or deletions.

2. **PDF Metadata & Structural Analysis Engine (`analyzer.py`)**:
   - PyMuPDF-powered deep metadata inspection: `creator`, `producer`, `creation_date`, `mod_date`, `page_count`, `embedded_images`, `fonts`, `embedded_signatures`, and metadata anomalies.
   - Robust date parsing for PDF date formats (`D:YYYYMMDDHHmmSS...`).
   - Detects manipulation signals including suspect software signatures (e.g., Photoshop, Canva, Illustrator, GIMP, InDesign), date chronology inversions (modification date preceding creation date), and unusually high font variety.
   - **Absolute Core Principle**: Never treats metadata signals as conclusive proof of fraud.

3. **Content Consistency Engine (`consistency.py`)**:
   - Cross-validates document claims against verified institutional records:
     - Student USN matching: Flags contradiction if extracted USN does not match the ticket claimant.
     - Student Name matching: Flags contradiction if extracted student name contradicts institutional enrollment records.
     - Date chronological validity: Confirms hospital admission precedes discharge, rest dates align with benefit claim dates, and event participation aligns with verified college schedules.
     - Institutional Event Roster verification: Cross-checks event benefit claims against certified Phase 5 event participant lists.
   - Explicitly returns structured anomalies with severity ratings (`CRITICAL`, `WARNING`, `INFO`).

4. **Duplicate & Token Similarity Detection (`duplicate_detector.py`)**:
   - SHA-256 cryptographic stream hashing for byte-identical duplicate detection across tickets.
   - Distinguishes legitimate same-student re-submissions from cross-student document recycling (flags critical risk if identical document was submitted by another student).
   - Token-level Jaccard similarity engine detects repeated boilerplate or shared text across independent documents without external dependencies.

5. **Human Review & Risk Triaging Desk**:
   - Accessible to assigned Lecturers, department HODs, and System Administrators.
   - Interactive review interface displaying anomaly risk breakdown, severity badges, extracted metadata summary, and side-by-side evidence preview.
   - Authorized reviewers record mandatory human findings: `CLEARED_LEGITIMATE`, `FLAGGED_SUSPICIOUS`, `REJECTED_FRAUDULENT`, or `ESCALATED_TO_HOD`.
   - **Absolute Core Principle**: AI never automatically accuses students or rejects benefit claims. All administrative actions require human authorization.

6. **Official PDF Accreditation Certificate Generation (`certificate_service.py`)**:
   - Generated upon HOD or Administrator benefit approval using PyMuPDF.
   - Features standard institutional header, unique Certificate ID (`CERT-YYYY-NNNNN`), student details, sanitized non-sensitive claim summary, issuing HOD identity, and timestamp.
   - Zero medical disclosures: Strict medical privacy maintained; diagnosis and prescription details are sanitized and never printed on official certificates.
   - Built-in visual security: Semi-transparent institutional diagonal watermark (*"OFFICIAL ACCREDITATION"*), border guilloche styling, and SHA-256 fingerprint box.
   - Offline QR Code Generator: Pure-Python PIL matrix QR generator with zero external network dependencies, encoding the public verification URL.

7. **Public QR Verification & Hash Integrity Verifier**:
   - Public Verification Endpoint (`/integrity/verify/<verification_code>/`): Publicly verifiable, enumeration-resistant route displaying masked student data (`1CS21***001`, `Aa*** Sh****`), certificate status, issue date, issuing department, and SHA-256 hash. Zero private medical data exposed.
   - Document Hash Checker (`/integrity/check-hash/`): Public tool allowing employers, verification bodies, or administrators to upload an AttendSync certificate or enter a SHA-256 hash to verify against the cryptographic registry (`VERIFIED_GENUINE_MATCH` vs `TAMPERED_HASH_MISMATCH`).

8. **Certificate Versioning & Revocation Workflows**:
   - Document updates or re-issuances automatically increment certificate versions (`v1` -> `v2`), marking prior versions as `SUPERSEDED`.
   - Explicit Revocation Workflow: HOD or Admin can formally revoke a certificate with a mandatory justification. Revoked certificates immediately display prominent revocation warnings on public verification endpoints.

9. **Automated Testing Suite**:
   - 15 dedicated unit and integration tests in `integrity/tests.py`:
     - PDF metadata extraction and suspect software detection.
     - Content consistency engine (USN contradiction, Name contradiction).
     - Duplicate detection (distinguishing same-student vs cross-student duplicate files).
     - Complete pipeline execution and anomaly report generation.
     - Human anomaly review and risk transition.
     - Certificate issuance, PDF generation, watermark, QR code, and SHA-256 fingerprint.
     - Certificate versioning (`v1` -> `v2` marks prior as `SUPERSEDED`).
     - Unapproved ticket rejection (only approved tickets can receive certificates).
     - Formal certificate revocation workflow.
     - Public verification endpoint privacy (USN and name masking, non-medical disclosure).
     - Hash verification tool (exact genuine match vs modified file tamper mismatch).
     - Tamper-evident audit log immutability (`IntegrityAuditLog` blocks update and delete).
     - RBAC security checks (Event Coordinator blocked from reviewing integrity reports).
     - Student privacy (students blocked from inspecting other students' anomaly reports).
   - **97 total tests** passing cleanly across all 7 phases.

---

## Phase 8: Dashboards, Analytics and Reporting (COMPLETED)

### Objectives Completed:
1. **Reporting Architecture (`reports` App)**:
   - `ReportLog`: Cryptographic audit record for every institutional report export tracking UUID pk, actor, department, report type, format (`PDF`, `EXCEL`, `CSV`), request parameters (JSON), generated row count, client IP address, and timestamp. Fully immutable: overridden `save()` and `delete()` reject modifications.
   - 12 institutional report types defined in `ReportType` TextChoices:
     - `STUDENT_ATTENDANCE`: Comprehensive student subject-by-subject attendance sheet.
     - `SUBJECT_ATTENDANCE`: Subject roster with attended/missed metrics and compliance status.
     - `SEMESTER_ATTENDANCE`: Semester-level attendance matrix.
     - `SECTION_ATTENDANCE`: Section cohort attendance report.
     - `DEPARTMENT_ATTENDANCE`: Department aggregate attendance overview.
     - `LOW_ATTENDANCE`: Critical shortage roster (<85% and <75% red alert list).
     - `BENEFIT_APPLICATIONS`: Benefit ticket claims log with approval status and dates.
     - `EVENT_PARTICIPATION`: Official event participant certification log.
     - `MEDICAL_APPLICATION_STATUS`: Non-clinical administrative medical verification progress report.
     - `APPROVAL_HISTORY`: HOD and administrative approval action history.
     - `TICKET_DEADLINE`: Upcoming and overdue ticket deadline tracking report.
     - `AUDIT_REPORT`: System security and administrative action audit log.

2. **Centralized Analytics Engine (`reports/services/analytics_service.py`)**:
   - `get_student_analytics(student_profile)`: Computes monthly attendance progression trend, subject-wise distribution, 85% compliance margin, and classes needed.
   - `get_lecturer_analytics(lecturer_profile)`: Calculates assigned subject class averages, critical low attendance student counts, today's teaching schedule, and pending review counts.
   - `get_hod_analytics(department, filters)`: Aggregates department overall attendance, attendance status distribution (Compliant >=85%, Shortage 75-84%, Critical <75%), section/subject comparisons, monthly attendance trends, benefit category breakdown, ticket status counts, overdue tickets, and unified approval action queues.
   - `get_admin_analytics()`: Computes institutional user counts across all roles, active vs inactive account breakdown, cross-department attendance comparison, system throughput metrics, security events, and audit overview.
   - `get_coordinator_analytics(user)`: Aggregates registered events, active vs completed counts, file import batches, matching statistics (`total_rows`, `matched_count`, `unmatched`, `duplicate_count`), pending certification queues, and linked tickets.

3. **Multi-Format Report Generator (`reports/services/report_generator.py`)**:
   - **PyMuPDF (`pymupdf`) PDF Typesetter**: Formats professional institutional PDF reports with formal masthead, department metadata box, zebra-striped data tables, right-aligned numeric metrics, pagination footer, and confidentiality notice.
   - **OpenPyXL (`openpyxl`) Excel Engine**: Generates styled `.xlsx` spreadsheets featuring navy header blocks, bold white titles, thin cell borders, alternating row fills, and auto-fitted column widths.
   - **Standard RFC-4180 CSV Engine**: Generates clean delimited exports for institutional archival and SIS ingestion.
   - **Formula Injection Defense**: All exported cells in Excel and CSV pass through `sanitize_cell()` to neutralize spreadsheet formula execution triggers (`=`, `+`, `-`, `@`, `\t`, `\r`).
   - **FERPA & HIPAA Medical Privacy Compliance**: Strict clinical confidentiality is enforced; private medical diagnoses, clinical statements, and prescriptions are strictly withheld from all general reports and exports.

4. **Role-Based Dashboards Modernization (`core/views.py`)**:
   - **Student Dashboard**: Live database integration, monthly attendance trend Chart.js chart, interactive What-If scenario simulator, approved certificates drawer, and shortage warnings.
   - **Lecturer Dashboard**: Live assigned courses & sections, today's class schedule with one-click attendance marking shortcuts, low-attendance roster (<85% & <75%) across assigned cohorts, and centralized pending verification queue.
   - **HOD Command Center**: Dynamic filters (semester, section, subject), executive metric cards, doughnut and bar charts for attendance distribution and section comparison, unified approvals hub (corrections, medical reviews, event benefits, exception requests, uncertified import batches, document anomalies), shortage master list, and real-time audit log.
   - **Administrator Console**: Institutional overview, user distribution, cross-department attendance chart, security event monitors, and audit overview.
   - **Event Coordinator Desk**: Zero mock data; pure database-driven registered events, batch imports, match diagnostics, and participant certification queue.

5. **Automated Testing Suite**:
   - 19 dedicated unit and integration tests in `reports/tests.py`:
     - Analytics calculation accuracy across Student, Lecturer, HOD, and Admin.
     - PDF, Excel, and CSV export generation for institutional report types.
     - Formula injection defense verification in both Excel and CSV.
     - Strict medical privacy enforcement (confirming sensitive diagnosis is withheld).
     - RBAC security checks: Student isolation, lecturer subject scoping, HOD department scoping, and event coordinator boundaries.
     - Immutable audit logging (`ReportLog` blocks modifications).
     - Real-time JSON Analytics API endpoint validation.
   - **116 total tests** passing cleanly across all 8 phases.

---

## Phase 9: Notifications, Deadlines, Exceptions and Appeals (COMPLETED)

### Objectives Completed:
1. **Notification System (`notifications` App)**:
   - `Notification`: UUID pk, user, title, message, notification_type (`DEADLINE_APPROACHING`, `DEADLINE_TODAY`, `TICKET_OVERDUE`, `CLARIFICATION_REQUESTED`, `PENDING_REVIEW`, `PENDING_HOD_APPROVAL`, `EXTENSION_GRANTED`, `EXCEPTION_DECIDED`, `APPEAL_DECIDED`, etc.), priority (`LOW`, `NORMAL`, `HIGH`, `URGENT`), related object references (`related_model`, `related_id`), direct navigation `target_url`, read status (`is_read`, `read_at`), and timestamps.
   - `NotificationPreference`: User-configurable delivery preferences (transactional email, advance deadline reminders, staff review alerts) with in-app notifications guaranteed as the default.
   - `NotificationDeliveryLog`: Immutable audit trail tracking channels (`IN_APP`, `EMAIL`), recipient address, delivery status (`DELIVERED`, `FAILED`, `SKIPPED`), and error telemetry.
   - Live Notification Center (`/notifications/`): Unread/urgent filters, mark as read, mark all read, and live unread navbar badge API (`/notifications/api/unread-count/`).

2. **Centralized Deadline Engine (`benefits/services/deadline_service.py`)**:
   - `AcademicHoliday`: Model capturing college-wide and department-specific institutional calendar holidays.
   - Centralized working-day calculator (`add_working_days`) strictly skipping weekends (Saturdays & Sundays) and registered academic holidays.
   - Standardized category deadline calculation (`calculate_category_deadline`) supporting `PRE_EVENT`, `POST_RETURN`, `POST_EVENT`, and `FLEXIBLE_EXCEPTION` rules with end-of-day 23:59:59 timestamping.
   - Effective deadline resolver (`get_effective_deadline`) accounting for approved extensions.
   - Overdue detection (`is_ticket_overdue`) and structured status dossiers (`get_deadline_dossier`).

3. **Automated Reminders & Deduplication (`notifications/services/reminder_service.py`)**:
   - Scans active tickets and automatically dispatches:
     - 48-Hour advance deadline warnings
     - Deadline-day urgent alerts
     - Overdue status notices
     - Pending student clarification reminders
     - Stalled reviewer and HOD approval alerts (>48h pending action)
   - `ReminderLog`: Deduplication registry enforcing unique compound keys (`{type}_{ticket}_{user}_{date}`) to guarantee no user receives redundant duplicate reminders on the same day.

4. **Safe Email Architecture (`notifications/services/email_service.py`)**:
   - Safe fallback: email disabled safely if credentials/host are unconfigured; in-app notification remains primary.
   - Address validation: rejects placeholder or simulated domains (`@example.com`, `test@`, `dummy@`).
   - FERPA/HIPAA medical privacy safeguard: strictly sanitizes and redacts clinical diagnosis, prescriptions, medications, and treatments from email content.

5. **Deadline Extensions Workflow (`benefits/services/extension_service.py`)**:
   - `DeadlineExtension`: Tracks ticket, original deadline, requested days (1-30), proposed deadline, extended deadline, justification reason, requestor, review status (`PENDING`, `APPROVED`, `REJECTED`), HOD reviewer, decision notes, and audit record.
   - Prevents duplicate pending extension requests.
   - Students see their updated effective deadline across dashboard, tickets table, and dossier.

6. **Medical Exceptions & Emergency Case Routing (`benefits/services/exception_service.py`)**:
   - `MedicalExceptionCase`: Structured dossier tracking exception category (`HOSPITALIZATION`, `EMERGENCY_TREATMENT`, `SERIOUS_ILLNESS`, `COMMUNICABLE_DISEASE`, `UNABLE_TO_SUBMIT`, `COMPASSIONATE_GROUNDS`), hospital/clinic name, admission/discharge dates, and explanation.
   - **Absolute Rule**: Late or emergency medical cases are routed to `EXCEPTION_REVIEW` for human evaluation and are NEVER auto-rejected based solely on deadline!
   - HOD adjudication grants or denies the exception with full audit logging and ticket timeline integration.

7. **Student Appeals System (`benefits/services/appeal_service.py`)**:
   - `TicketAppeal`: Server-generated unique appeal ID (`APL-YYYY-NNNNN`), rejected ticket link, student profile, grounds justification, statutory appeal deadline (7 working days), assigned reviewer, adjudication status (`PENDING`, `UNDER_REVIEW`, `UPHELD`, `DISMISSED`), decision reason, and audit trail.
   - Strictly prevents unauthorized duplicate appeals (maximum 1 appeal per rejected ticket).
   - Upheld appeals automatically approve the ticket, execute attendance adjustments, and notify the student.

8. **Reviewer Task Management Hub (`benefits/services/task_queue_service.py`)**:
   - Unified Reviewer Task Hub (`/benefits/tasks/`) providing prioritized, age-annotated queues:
     - Lecturer pending review queue
     - Coordinator event participant verification queue
     - HOD final approval queue
     - Clarification pending queue
     - Overdue application queue
     - Student appeal review queue
     - Medical exception emergency queue
     - Pending deadline extension queue

9. **Automated Testing Suite**:
   - 22 dedicated unit and integration tests in `notifications/tests.py`:
     - Working days calculation and weekend skipping.
     - Academic holiday skipping via `AcademicHoliday`.
     - Centralized category deadline calculation.
     - Reminder generation and `ReminderLog` deduplication.
     - Safe email validation and clinical privacy sanitization.
     - Deadline extension request, duplicate prevention, and HOD approval/rejection.
     - Medical exception case routing (preventing auto-rejection) and HOD granting.
     - Student appeal filing, duplicate prevention, and HOD upholding/dismissing.
     - Notification delivery logging, unread counting, and mark-as-read state.
     - Reviewer task queues with ticket age and urgency annotations.
     - Overdue ticket detection.
   - **138 total tests** passing cleanly across all 9 phases.

---

## Phase 10: Final Testing, Security Hardening, and Deployment (COMPLETED)

### Objectives Completed:
1. **Security Testing & Hardening**:
   - Audit trail immutability: `AuditLog` model level enforcement (`delete()` and `save()` guards) preventing unauthorized modifications or record deletion.
   - Zero raw media file exposure: Replaced all direct `.file.url` links with permission-checked, role-gated, audit-logged download views (`benefits:ticket_document_download`, `events:batch_file_download`, `medical:serve_scan`).
   - IDOR prevention: All student, lecturer, and administrative endpoints strictly verify entity ownership and departmental authorization.
   - HIPAA/FERPA medical confidentiality: Event Coordinators are strictly blocked from medical records; transactional emails redact clinical keywords.
   - Cryptographic verification code entropy: Public certificate QR verification uses 128-bit cryptographically secure tokens (`secrets.token_hex(16)`), preventing enumeration attacks.
   - Brute-force protection: 5-failure threshold triggers temporary 15-minute lockouts.

2. **System Health & Observability**:
   - Created `/health/` operational endpoint returning database connectivity status, latency metrics, and system diagnostics for load balancers.
   - Production structured logging configuration (`LOGGING`) formatting errors, security events, and audit actions.

3. **Production Configuration & Assets**:
   - PostgreSQL engine configuration in `config/settings.py` with environment variable overrides.
   - WhiteNoise static asset middleware auto-detection.
   - HSTS and secure cookie settings (`SECURE_HSTS_SECONDS`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`).
   - Production secrets enforcement: Disallows insecure default keys when `DEBUG=False`.
   - Comprehensive `requirements.txt` with pinned dependencies.
   - Full `.env.example` template with security, database, and email guidelines.
   - `deploy/backup_database.py`: Non-destructive backup utility with SHA-256 integrity verification.
   - `deploy/nginx.conf`: Hardened reverse proxy configuration with internal media directives and SSL termination.
   - `deploy/attendsync.service`: Gunicorn systemd service unit.
   - `deploy/DEPLOYMENT_GUIDE.md`: Complete Linux deployment documentation.

4. **Automated Testing Suite**:
   - 150 automated tests passing cleanly across all 10 apps (100% pass rate, 0 errors, 0 failures in ~160s).
   - Zero Django system check issues identified.

