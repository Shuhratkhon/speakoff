#!/bin/sh
# Send the committed code to the Tokyo VPS (Contabo, 2026-12-07) and restart Speakoff there.
# Run from the project folder in Git Bash:  sh deploy/deploy_vps.sh
# Only files in git are sent (models/ and server/data/ stay as they are on the server).
set -e
KEY="$HOME/.ssh/speakoff_vps"; HOST=root@204.57.35.205
git archive HEAD | ssh -i "$KEY" $HOST "tar -x -C /opt/speakoff && chown -R speakoff:speakoff /opt/speakoff && systemctl restart speakoff"
echo "deployed $(git log -1 --format=%h); the app is up again in about 30 s"
