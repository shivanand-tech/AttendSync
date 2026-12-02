# AttendSync Enterprise Production Deployment Guide

This guide describes how to deploy AttendSync in a hardened production environment on Linux (Ubuntu 22.04 LTS / Debian 12 / RHEL 9) using PostgreSQL 15+, Gunicorn, Nginx, and systemd.

---

## 1. System Prerequisites

Install required operating system packages:
```bash
sudo apt update && sudo apt install -y \
    python3.11 \
    python3.11-venv \
    python3.11-dev \
    postgresql \
    postgresql-contrib \
    libpq-dev \
    nginx \
    certbot \
    python3-certbot-nginx \
    git \
    ufw
```

---

## 2. PostgreSQL Database Setup

Connect to PostgreSQL and create the dedicated database, user, and permissions:
```bash
sudo -u postgres psql
```

Execute SQL commands:
```sql
CREATE DATABASE attendsync_db;
CREATE USER attendsync_user WITH PASSWORD 'StrongSecureDatabasePassword2026!';
ALTER ROLE attendsync_user SET client_encoding TO 'utf8';
ALTER ROLE attendsync_user SET default_transaction_isolation TO 'read committed';
ALTER ROLE attendsync_user SET timezone TO 'Asia/Kolkata';
GRANT ALL PRIVILEGES ON DATABASE attendsync_db TO attendsync_user;
\q
```

---

## 3. Application Installation

1. Create application directory and clone codebase:
```bash
sudo mkdir -p /var/www/attendsync
sudo chown -R www-data:www-data /var/www/attendsync
cd /var/www/attendsync
git clone <REPO_URL> .
```

2. Setup virtual environment:
```bash
python3.11 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

3. Configure Production Environment Variables:
```bash
cp .env.example .env
nano .env
```
Ensure the following variables are configured:
- `DEBUG=False`
- `SECRET_KEY=<generate a 50-char random key>`
- `ALLOWED_HOSTS=attendsync.college.edu`
- `CSRF_TRUSTED_ORIGINS=https://attendsync.college.edu`
- `DB_ENGINE=postgresql`
- `DB_NAME=attendsync_db`
- `DB_USER=attendsync_user`
- `DB_PASSWORD=StrongSecureDatabasePassword2026!`
- `SECURE_SSL_REDIRECT=True`
- `SESSION_COOKIE_SECURE=True`
- `CSRF_COOKIE_SECURE=True`
- `SECURE_HSTS_SECONDS=31536000`

---

## 4. Database Migrations & Static Files

Execute schema migrations and collect static assets:
```bash
source venv/bin/activate
python manage.py migrate --noinput
python manage.py collectstatic --noinput
```

Create production administrator (Superuser):
```bash
python manage.py createsuperuser
```

---

## 5. Storage & File Permissions

Create private directories for logs, media uploads, and backups:
```bash
sudo mkdir -p /var/log/attendsync /var/www/attendsync/media /var/www/attendsync/backups
sudo chown -R www-data:www-data /var/log/attendsync /var/www/attendsync/media /var/www/attendsync/backups
sudo chmod 750 /var/www/attendsync/media
```

---

## 6. Systemd Service Configuration

1. Install service unit file:
```bash
sudo cp deploy/attendsync.service /etc/systemd/system/attendsync.service
sudo systemctl daemon-reload
sudo systemctl enable attendsync
sudo systemctl start attendsync
```

2. Check status:
```bash
sudo systemctl status attendsync
```

---

## 7. Nginx & SSL Configuration

1. Install Nginx configuration:
```bash
sudo cp deploy/nginx.conf /etc/nginx/sites-available/attendsync
sudo ln -s /etc/nginx/sites-available/attendsync /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
```

2. Issue SSL Certificate via Let's Encrypt:
```bash
sudo certbot --nginx -d attendsync.college.edu
```

3. Test and restart Nginx:
```bash
sudo nginx -t
sudo systemctl restart nginx
```

---

## 8. Health Check Verification

Probe the application health endpoint:
```bash
curl -i https://attendsync.college.edu/health/
```
Expected response:
```json
HTTP/2 200
content-type: application/json

{
  "status": "ok",
  "database": "healthy",
  "db_latency_ms": 1.42,
  "environment": "production",
  "timestamp": "2026-11-30T22:25:00.000000+05:30",
  "system": "AttendSync",
  "version": "1.0.0"
}
```

---

## 9. Automated Database Backup Cron Job

Setup nightly backup at 02:00 AM:
```bash
sudo crontab -e
```
Add the cron line:
```cron
0 2 * * * /var/www/attendsync/venv/bin/python /var/www/attendsync/deploy/backup_database.py >> /var/log/attendsync/backup.log 2>&1
```

---

## 10. Rollback Procedure

If a deployment fails:
1. Stop the application: `sudo systemctl stop attendsync`
2. Checkout previous stable commit: `git checkout <previous_commit>`
3. Run reverse migrations if necessary: `python manage.py migrate <app_name> <migration_number>`
4. Restore previous database snapshot if needed:
   `pg_restore -d attendsync_db -c /var/www/attendsync/backups/attendsync_backup_pg_<timestamp>.sql.gz`
5. Restart application: `sudo systemctl start attendsync`
