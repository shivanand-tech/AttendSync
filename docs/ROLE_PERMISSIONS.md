# AttendSync — Role-Based Access Control (RBAC) Specification

## 1. Principles of Authorization

1. **Deny by Default**: Any unauthenticated request to a protected endpoint is halted and redirected to `/auth/login/?next=<path>`.
2. **Server-Side Enforcement**: Security is never dependent on frontend button visibility. Every view enforces role checks on the backend.
3. **Cross-Role Isolation**: Students cannot see or inspect other students' profiles or administrative routes; lecturers cannot access HOD approvals or administrative settings.
4. **Department Boundary Scoping**: HODs have full management authority within their own department, but are strictly prohibited (HTTP 403) from accessing or modifying records belonging to another department.
5. **Self-Service Restrictions**: Students can view only their own academic profile and attendance records; lecturers can view only their assigned courses and conduct sessions for assigned cohorts.

---

## 2. Role Permissions Matrix (Phase 9 Update)

| Capability / Route | Student | Lecturer | Event Coordinator | Head of Dept (HOD) | Admin |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Student Dashboard** (`/dashboard/student/`) | Yes | No (403) | No (403) | No (403) | Yes (Superuser) |
| **Lecturer Dashboard** (`/dashboard/lecturer/`) | No (403) | Yes | No (403) | No (403) | Yes (Superuser) |
| **Coordinator Desk** (`/dashboard/coordinator/`) | No (403) | No (403) | Yes | No (403) | Yes (Superuser) |
| **HOD Portal** (`/dashboard/hod/`) | No (403) | No (403) | No (403) | Yes | Yes (Superuser) |
| **Admin Console** (`/dashboard/admin/`) | No (403) | No (403) | No (403) | No (403) | Yes |
| **Notifications Center** (`/notifications/`) | Yes (Own) | Yes (Own) | Yes (Own) | Yes (Own) | Yes (Own) |
| **Notification Preferences** (`/notifications/preferences/`) | Yes (Own) | Yes (Own) | Yes (Own) | Yes (Own) | Yes (Own) |
| **Reviewer Tasks Hub** (`/benefits/tasks/`) | No (403) | Yes (Assigned) | Yes (Assigned) | Yes (Dept Queues) | Yes (System Queues) |
| **Academic Holiday Calendar** (`/benefits/holidays/`) | Yes (View) | Yes (View) | Yes (View) | Yes (Manage) | Yes (Manage) |
| **Request Deadline Extension** (`/benefits/ticket/<id>/request-extension/`) | Yes (Own Ticket) | Yes (Assigned) | No (403) | No (403) | Yes |
| **Review Extension Request** (`/benefits/extension/<id>/review/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Review Medical Exception** (`/benefits/exception/<id>/review/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Review Student Appeal** (`/benefits/appeal/<id>/review/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Reports Center** (`/reports/`) | Yes (Student Types) | Yes (Lecturer Types) | Yes (Event Types) | Yes (Dept Types) | Yes (All Types) |
| **Export Official Reports** (`/reports/export/`) | Yes (Student Attendance) | Yes (Assigned Subjects) | Yes (Event Participation) | Yes (Dept Scoped) | Yes (All Types) |
| **Reports Analytics API** (`/reports/api/analytics/`) | Yes (Student Scope) | Yes (Lecturer Scope) | Yes (Coordinator Scope) | Yes (Dept Scope) | Yes (System Scope) |
| **My Academic Profile** (`/academic/my-profile/`) | Yes | No (403) | No (403) | No (403) | Yes |
| **My Teaching Assignments** (`/academic/my-assignments/`) | No (403) | Yes | No (403) | No (403) | Yes |
| **Student Attendance Portal** (`/attendance/student/`) | Yes | No (403) | No (403) | No (403) | Yes (Superuser) |
| **Faculty Attendance Workspace** (`/attendance/lecturer/`) | No (403) | Yes | No (403) | No (403) | Yes (Superuser) |
| **Session Initiation** (`/attendance/sessions/create/`) | No (403) | Yes (Assigned) | No (403) | No (403) | Yes |
| **Mark Attendance** (`/attendance/sessions/<id>/mark/`) | No (403) | Yes (Assigned) | No (403) | No (403) | Yes |
| **Session Detail Log** (`/attendance/sessions/<id>/`) | No (403) | Yes (Assigned) | No (403) | Yes (Own Dept) | Yes |
| **Request Correction** (`/attendance/records/<id>/correct/`) | No (403) | Yes (Session Prof) | No (403) | No (403) | Yes |
| **HOD Attendance Desk** (`/attendance/hod/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Review Correction Request** (`/attendance/corrections/<id>/review/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Attendance Policy Config** (`/attendance/policy/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Export Attendance Reports** (`/attendance/reports/export/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Student Directory & CRUD** (`/academic/students/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Faculty Directory & CRUD** (`/academic/lecturers/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Subject Catalog & CRUD** (`/academic/subjects/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Class Sections & Cohorts** (`/academic/sections/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Faculty-Subject Assignments** (`/academic/assignments/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Bulk Excel Import Pipeline** (`/academic/import/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Student Benefit Desk** (`/benefits/student/`) | Yes | No (403) | No (403) | No (403) | Yes |
| **Apply for Benefit / Leave** (`/benefits/apply/`) | Yes | No (403) | No (403) | No (403) | Yes |
| **Ticket Dossier & Timeline** (`/benefits/ticket/<id>/`) | Yes (Own Ticket) | Yes (Own Dept) | No (403) | Yes (Own Dept) | Yes |
| **Submit Clarification** (`/benefits/ticket/<id>/clarification/`) | Yes (Own Ticket) | No (403) | No (403) | No (403) | Yes |
| **Submit Appeal** (`/benefits/ticket/<id>/appeal/`) | Yes (Own Ticket) | No (403) | No (403) | No (403) | Yes |
| **Lecturer Verification Queue** (`/benefits/lecturer/`) | No (403) | Yes | No (403) | Yes (Own Dept) | Yes |
| **Lecturer Ticket Review** (`/benefits/lecturer/review/<id>/`) | No (403) | Yes (Assigned) | No (403) | Yes (Own Dept) | Yes |
| **HOD Benefit Approvals** (`/benefits/hod/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **HOD Ticket Review & Adjustment** (`/benefits/hod/review/<id>/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Benefit Category Configuration** (`/benefits/categories/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes (All Depts) |
| **Events Catalog** (`/events/`) | Yes | Yes | Yes | Yes | Yes |
| **Event Dossier & Roster** (`/events/<id>/`) | Yes | Yes | Yes | Yes | Yes |
| **Create Event** (`/events/new/`) | No (403) | No (403) | Yes | Yes | Yes |
| **Edit Event** (`/events/<id>/edit/`) | No (403) | No (403) | Yes | Yes | Yes |
| **Upload Participant Roster** (`/events/<id>/import/`) | No (403) | No (403) | Yes | Yes | Yes |
| **Preview & Commit Import Batch** (`/events/batch/<id>/preview/`) | No (403) | No (403) | Yes | Yes | Yes |
| **Certify Participant Batch** (`/events/batch/<id>/certify/`) | No (403) | No (403) | Yes | Yes | Yes |
| **Participant Import History & Audit** (`/events/history/`) | No (403) | No (403) | Yes | Yes | Yes |
| **Export Participants CSV** (`/events/<id>/export-csv/`) | No (403) | No (403) | Yes | Yes | Yes |
| **Upload Medical Evidence** (`/medical/upload/<ticket_id>/`) | Yes (Own Ticket) | Yes (Own Dept) | No (403) | Yes (Own Dept) | Yes |
| **Medical Side-by-Side Review** (`/medical/review/<doc_id>/`) | Yes (Own Doc, View-Only) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **Save Transcription Corrections** (`/medical/save-corrections/<doc_id>/`) | No (403) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **Verify Medical Evidence** (`/medical/verify/<doc_id>/`) | No (403) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **Download Typeset PDF** (`/medical/download-pdf/<doc_id>/`) | Yes (Own Doc) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **View Raw Medical Scan** (`/medical/scan/<doc_id>/`) | Yes (Own Doc) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **Retry OCR Processing** (`/medical/retry-ocr/<doc_id>/`) | No (403) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **Anomaly Report Detail** (`/integrity/report/<id>/`) | Yes (Own Report) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **Human Anomaly Review** (`/integrity/report/<id>/review/`) | No (403) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **Trigger Document Scan** (`/integrity/ticket/<ticket_id>/scan/`) | No (403) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **Issue Official Certificate** (`/integrity/certificate/issue/<ticket_id>/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes |
| **Certificate Detail** (`/integrity/certificate/<id>/`) | Yes (Own Cert) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **Download Certificate PDF** (`/integrity/certificate/<id>/download-pdf/`) | Yes (Own Cert) | Yes (Assigned/Dept) | No (403) | Yes (Own Dept) | Yes |
| **Revoke Certificate** (`/integrity/certificate/<id>/revoke/`) | No (403) | No (403) | No (403) | Yes (Own Dept) | Yes |
| **Public QR Verification** (`/integrity/verify/<code>/`) | Public | Public | Public | Public | Public |
| **Document Hash Checker** (`/integrity/check-hash/`) | Public | Public | Public | Public | Public |
