#!/bin/bash
cd /Users/sham_sara/Desktop/figura-PWA
chmod +x scripts/deploy_sweden.sh
echo "Starting Sweden Central Container Apps deploy…"
./scripts/deploy_sweden.sh 2>&1 | tee /Users/sham_sara/Desktop/figura-PWA/deploy.log
echo
echo "Done. Log: deploy.log"
echo "Press Enter to close…"
read
