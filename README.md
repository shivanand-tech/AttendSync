# AttendSync — Enterprise College Attendance & Benefit Governance Portal

<p align="center">
  <strong>Smart Attendance Monitoring. Transparent Benefit Governance. Secure Academic Administration.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Django-Powered-092E20?logo=django" alt="Django Powered" />
  <img src="https://img.shields.io/badge/Python-Backend-blue?logo=python" alt="Python Backend" />
  <img src="https://img.shields.io/badge/Database-SQLite%20%7C%20PostgreSQL-336791?logo=postgresql" alt="Database SQLite | PostgreSQL" />
  <img src="https://img.shields.io/badge/UI-Bootstrap%205-7952B3?logo=bootstrap" alt="UI Bootstrap 5" />
  <img src="https://img.shields.io/badge/Status-Development-orange" alt="Status Development" />
</p>

---

## 1. Project Overview

**AttendSync** is a centralized, role-based academic attendance and student benefit management portal designed for colleges and universities.

Traditional college attendance management often depends on manual registers, spreadsheets, physical certificates and disconnected approval processes. This creates difficulties in monitoring attendance, processing On-Duty (OD) requests, handling medical applications and maintaining transparent academic records.

AttendSync aims to simplify these processes through a unified digital platform.

The system provides dedicated portals for students, faculty, reviewers, Heads of Department, UG Coordinators and administrators.

Its primary objective is to improve attendance transparency, streamline student benefit applications, automate approval workflows and provide reliable academic reporting.

### Core Objectives

- Centralized attendance monitoring.
- Enforcement of institutional attendance policies, including the 85% minimum threshold.
- Automated attendance shortage calculations.
- Digital OD and medical benefit applications.
- Multi-level application review and approval.
- Department-level academic administration.
- Transparent notifications and audit records.
- Centralized reporting and analytics.

---

## 2. Key Features

### 2.1 Attendance Management

- 85% minimum attendance eligibility monitoring.
- Real-time attendance percentage calculations.
- Separate tracking of raw and adjusted attendance.
- Attendance shortage identification.
- Classes-needed calculations.
- Safe bunk margin calculations.
- Attendance correction request workflow.
- Attendance policy configuration.
- Student attendance dashboards.

### 2.2 Student Benefit Management

- Digital On-Duty applications.
- Medical benefit applications.
- Document submission and verification.
- Unique application tracking numbers.
- Multi-level approval workflow.
- Application status tracking.
- Reviewer task management.
- HOD-level approval and rejection.
- Student clarification and resubmission workflows.
- Appeal management where configured.

### 2.3 Academic Management

- Department-level academic management.
- Student and faculty management.
- Course and subject organization.
- Academic records management.
- Department-level oversight.
- UG Coordinator management.
- Academic policy administration.

### 2.4 Event Management

- Institutional event management.
- Participant registration and verification.
- Student participation records.
- Event attendance management.
- Coordinator-level event administration.

### 2.5 Reports and Analytics

- Attendance reports.
- Student benefit reports.
- Department-level reporting.
- Application status reports.
- Academic performance insights.
- PDF and Excel exports where configured.

### 2.6 Notifications and Audit Management

- Application status notifications.
- Approval and rejection updates.
- Student activity notifications.
- Administrative activity tracking.
- Audit logging for important operations.

---

## 3. Role-Based Access Control (RBAC)

AttendSync follows a role-based access model to ensure users can access only the functionality permitted by their assigned roles.

| Role           | Main Responsibilities                                                      |
| -------------- | -------------------------------------------------------------------------- |
| Student        | View attendance, submit benefit applications and track application status. |
| Faculty        | Manage assigned academic activities and attendance records.                |
| Reviewer       | Review assigned benefit applications and provide decisions.                |
| HOD            | Department oversight, attendance monitoring and benefit approvals.         |
| UG Coordinator | Academic coordination and authorized application oversight.                |
| Administrator  | User management, system configuration and institutional administration.    |

Access permissions are enforced through the application's authentication and authorization mechanisms.

---

## 4. System Architecture

AttendSync follows a Django-based Model-View-Template architecture.

The frontend communicates with Django views through URL routing. Authentication and authorization determine access to application functionality. Django models and ORM manage database operations.

### 4.1 Complete System Connectivity Diagram

```mermaid
flowchart TB

    USERS["College Users"]

    USERS --> STUDENT["Student Portal"]
    USERS --> FACULTY["Faculty Portal"]
    USERS --> REVIEWER["Reviewer Portal"]
    USERS --> HOD["HOD Portal"]
    USERS --> COORD["UG Coordinator Portal"]
    USERS --> ADMIN["Admin Portal"]

    STUDENT --> AUTH["Authentication & RBAC"]
    FACULTY --> AUTH
    REVIEWER --> AUTH
    HOD --> AUTH
    COORD --> AUTH
    ADMIN --> AUTH

    AUTH --> FRONTEND["Django Templates & Frontend"]

    FRONTEND --> URLS["Django URL Routing"]
    URLS --> VIEWS["Django Views"]

    subgraph BACKEND["Django Backend Application"]
        VIEWS --> ACC["Accounts"]
        VIEWS --> ACADEMIC["Academic Management"]
        VIEWS --> ATT["Attendance Management"]
        VIEWS --> BENEFITS["Benefit Management"]
        VIEWS --> EVENTS["Event Management"]
        VIEWS --> REPORTS["Reports"]
        VIEWS --> NOTIFY["Notifications"]
        VIEWS --> CORE["Core Services"]
    end

    ACC --> ORM["Django Models & ORM"]
    ACADEMIC --> ORM
    ATT --> ORM
    BENEFITS --> ORM
    EVENTS --> ORM
    REPORTS --> ORM
    NOTIFY --> ORM
    CORE --> ORM

    ORM --> DB[("Database")]

    REPORTS --> EXPORT["PDF / Excel Exports"]
    NOTIFY --> ALERTS["User Notifications"]

    style USERS fill:#172554,color:#fff
    style AUTH fill:#1d4ed8,color:#fff
    style DB fill:#166534,color:#fff
```

### 4.2 Application Request Flow

```mermaid
flowchart TD
    A["User Opens Application"] --> B["Login"]
    B --> C["Authentication"]
    C --> D{"Credentials Valid?"}

    D -->|No| E["Display Login Error"]
    E --> B

    D -->|Yes| F["Identify User Role"]
    F --> G["Check Permissions"]
    G --> H["Load Role-Based Dashboard"]
    H --> I["User Performs Action"]
    I --> J["Django View Processes Request"]
    J --> K["Model / ORM Database Operation"]
    K --> L["Return Response"]
    L --> M["Update User Interface"]
```

### 4.3 Benefit Approval Workflow

```mermaid
flowchart TD
    A["Student Submits Application"] --> B["Application Validation"]
    B --> C["Reviewer Assessment"]
    C --> D{"Reviewer Decision"}

    D -->|Clarification| E["Student Provides Information"]
    E --> C

    D -->|Reject| F["Rejection & Status Notification"]
    D -->|Recommend| G["HOD Review"]

    G --> H{"HOD Decision"}

    H -->|Approve| I["Benefit Approved"]
    H -->|Reject| J["Application Rejected"]
    H -->|Request Details| E

    I --> K["Attendance Adjustment if Applicable"]
    K --> L["Audit Record & Notification"]
    J --> L
    F --> L
```

*The diagrams describe the intended high-level architecture and workflow. Actual transitions depend on the implemented application logic and configured approval rules.*

---

## 5. Technology Stack

| Component       | Technology                                      |
| --------------- | ----------------------------------------------- |
| Backend         | Python and Django                               |
| Frontend        | HTML, CSS and JavaScript                        |
| UI Framework    | Bootstrap 5                                     |
| Database        | SQLite / PostgreSQL, depending on configuration |
| Authentication  | Django Authentication                           |
| Database Access | Django ORM                                      |
| Reports         | PDF and Excel generation                        |
| Version Control | Git and GitHub                                  |

Additional libraries and integrations should be documented according to the actual dependencies in `requirements.txt`.

---

## 6. Project Structure

The project is organized into Django applications based on their responsibilities.

```text
AttendSync/
│
├── accounts/
│   ├── models.py
│   ├── views.py
│   ├── urls.py
│   └── ...
│
├── academic/
│
├── attendance/
│
├── benefits/
│
├── events/
│
├── reports/
│
├── notifications/
│
├── core/
│
├── templates/
│
├── static/
│
├── media/
│
├── manage.py
├── requirements.txt
├── .gitignore
├── .env.example
└── README.md
```

*This is an illustrative structure. Refer to the actual repository for the complete application directory structure.*

---

## 7. Prerequisites

Before installing AttendSync, ensure the following are available:

- Python compatible with the project's Django version.
- Git.
- pip package manager.
- A terminal such as PowerShell.
- SQLite for local development, or PostgreSQL if configured.

---

## 8. Local Installation and Setup

### Step 1: Clone the Repository

```bash
git clone YOUR_GITHUB_REPOSITORY_URL
cd AttendSync
```

### Step 2: Create a Virtual Environment

Windows PowerShell:

```powershell
python -m venv venv
```

### Step 3: Activate the Environment

```powershell
.\venv\Scripts\Activate.ps1
```

### Step 4: Install Dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### Step 5: Configure Environment Variables

If the project uses environment variables, create a local `.env` file using the example configuration:

```powershell
Copy-Item .env.example .env
```

Update the values according to your local environment.

Never publish actual passwords, API keys or production credentials.

### Step 6: Apply Database Migrations

```powershell
python manage.py migrate
```

### Step 7: Create an Administrator

```powershell
python manage.py createsuperuser
```

### Step 8: Run the Development Server

```powershell
python manage.py runserver
```

Open the application:

[http://127.0.0.1:8000/](http://127.0.0.1:8000/)

---

## 9. Environment Variables

Environment variables depend on the project's actual settings configuration.

Common configuration examples include:

| Variable               | Purpose                              |
| ---------------------- | ------------------------------------ |
| `SECRET_KEY`           | Django cryptographic signing key     |
| `DEBUG`                | Development or production debug mode |
| `ALLOWED_HOSTS`        | Permitted application hosts          |
| `CSRF_TRUSTED_ORIGINS` | Trusted CSRF origins                 |
| `DB_ENGINE`            | Database backend                     |
| `DB_NAME`              | Database name                        |
| `DB_USER`              | Database username                    |
| `DB_PASSWORD`          | Database password                    |
| `DB_HOST`              | Database host                        |
| `DB_PORT`              | Database port                        |

Production deployments should use secure environment-specific values.

---

## 10. Automated Testing

AttendSync uses Django's testing framework to validate application functionality.

Run the complete test suite:

```powershell
python manage.py test
```

Run tests for individual applications:

```powershell
python manage.py test accounts
python manage.py test academic
python manage.py test attendance
python manage.py test benefits
python manage.py test events
python manage.py test reports
python manage.py test notifications
python manage.py test core
```

Tests may cover:

- Authentication and role permissions.
- Attendance calculations.
- Attendance eligibility.
- Benefit application workflows.
- Approval permissions.
- Department-level access restrictions.
- Notifications.
- Reporting and exports.
- Audit logging.
- Database operations.

**Testing status:** Update this section with the actual number of tests passed, failed and skipped after running the current test suite.

---

## 11. Security Architecture

AttendSync incorporates security practices intended to protect institutional information.

Key security areas include:

- Role-based access control.
- Server-side authentication and authorization.
- User ownership and permission checks.
- Secure environment variable management.
- Input validation.
- Protection of confidential application documents.
- Audit logging for sensitive operations.
- Restricted administrative functionality.

### Security Recommendations

For production deployment:

1. Set `DEBUG=False`.
2. Use a strong, unique Django `SECRET_KEY`.
3. Configure secure HTTPS connections.
4. Configure trusted hosts and CSRF origins.
5. Restrict access to uploaded documents.
6. Protect database credentials.
7. Configure database backups.
8. Review access permissions regularly.

Security features and regulatory compliance should be independently tested and verified before making formal compliance claims.

---

## 12. Screenshots and Application Preview

Add screenshots of the actual implemented application to demonstrate the interface and functionality.

Recommended screenshots:

| Screenshot            | Description                            |
| --------------------- | -------------------------------------- |
| Login Page            | User authentication interface          |
| Student Dashboard     | Attendance and benefit overview        |
| Faculty Portal        | Academic and attendance management     |
| Reviewer Portal       | Application review and task management |
| HOD Portal            | Departmental administration            |
| UG Coordinator Portal | Academic coordination                  |
| Admin Portal          | System administration                  |
| Attendance Page       | Attendance tracking and calculations   |
| Benefit Approval      | Application review and approval        |
| Reports Page          | Academic and administrative reports    |

Suggested screenshot directory:

```text
screenshots/
├── login.png
├── student-dashboard.png
├── faculty-dashboard.png
├── reviewer-dashboard.png
├── hod-dashboard.png
├── coordinator-dashboard.png
├── admin-dashboard.png
└── reports.png
```

---

## 13. Known Limitations and Future Enhancements

The following are potential areas for further development, depending on the current implementation.

- Advanced attendance analytics.
- Automated notifications and reminders.
- Enhanced OCR-based medical document processing.
- Improved document verification.
- Additional institutional integrations.
- Advanced reporting dashboards.
- Mobile-friendly experience.
- Production deployment and monitoring.
- More extensive security and performance testing.

---

## 14. Contribution

Contributions, suggestions and improvements are welcome.

To contribute:

1. Fork the repository.
2. Create a new feature branch.
3. Make your changes.
4. Test the implementation.
5. Submit a pull request describing your changes.

---

## 15. License

A license has not yet been specified.

Add an appropriate open-source license before permitting reuse or redistribution.

---

<p align="center">   <strong>AttendSync</strong>   <br/>   Simplifying Attendance. Streamlining Student Benefits.   <br/><br/>   Built to make academic administration smarter, more transparent and efficient. </p>

