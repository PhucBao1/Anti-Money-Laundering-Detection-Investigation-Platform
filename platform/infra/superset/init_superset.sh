#!/bin/bash
# Superset initialization script — runs once on first startup.
# Creates admin user, initializes DB, loads example data sources.
#
# Usage: automatically called by Docker entrypoint
# Manual: docker exec superset bash /docker-entrypoint-initdb.d/init_superset.sh

set -e

echo "Initializing Superset..."

# Upgrade DB schema
superset db upgrade

# Create admin user
superset fab create-admin \
    --username "${ADMIN_USERNAME:-admin}" \
    --firstname "Fraud" \
    --lastname "Admin" \
    --email "${ADMIN_EMAIL:-admin@fraud-platform.com}" \
    --password "${ADMIN_PASSWORD:-admin}"

# Load default roles and permissions
superset init

echo "Superset initialized. Access at http://localhost:8088"
echo "  Username: ${ADMIN_USERNAME:-admin}"
echo "  Password: ${ADMIN_PASSWORD:-admin}"
