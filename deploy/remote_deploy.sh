#!/usr/bin/env bash
# Runs ON the EC2 instance. Jenkins pipes this file over SSH:
#   ssh ec2-user@<ip> "bash -s -- <image:tag>" < deploy/remote_deploy.sh
#
# It pulls the new image, swaps the running container, checks /health,
# and rolls back to the previous image if the new one isn't healthy.
set -euo pipefail

IMAGE="${1:?usage: remote_deploy.sh <image:tag>}"
CONTAINER="rag-assistant"
ENV_FILE="$HOME/rag.env"
PORT="${PORT:-80}"

if [ ! -f "$ENV_FILE" ]; then
    echo "ERROR: $ENV_FILE not found. Create it first (see deploy/rag.env.example)."
    exit 1
fi

start_container() {
    docker run -d --name "$CONTAINER" --restart unless-stopped \
        -p "$PORT:8000" --env-file "$ENV_FILE" "$1" > /dev/null
}

wait_for_health() {
    for _ in $(seq 1 20); do
        if curl -fsS "http://localhost:$PORT/health" > /dev/null 2>&1; then
            return 0
        fi
        sleep 3
    done
    return 1
}

PREVIOUS_IMAGE="$(docker inspect --format '{{.Config.Image}}' "$CONTAINER" 2>/dev/null || true)"

echo "Pulling $IMAGE"
docker pull "$IMAGE"

echo "Replacing container (previous image: ${PREVIOUS_IMAGE:-none})"
docker rm -f "$CONTAINER" > /dev/null 2>&1 || true
start_container "$IMAGE"

echo "Waiting for the health check"
if wait_for_health; then
    echo "Deployed $IMAGE"
    curl -fsS "http://localhost:$PORT/health"; echo
    docker image prune -f > /dev/null   # remove old, unused images to save disk space
    exit 0
fi

echo "ERROR: $IMAGE did not become healthy. Last log lines:"
docker logs --tail 40 "$CONTAINER" || true
docker rm -f "$CONTAINER" > /dev/null 2>&1 || true

if [ -n "$PREVIOUS_IMAGE" ] && [ "$PREVIOUS_IMAGE" != "$IMAGE" ]; then
    echo "Rolling back to $PREVIOUS_IMAGE"
    start_container "$PREVIOUS_IMAGE"
    if wait_for_health; then
        echo "Rollback succeeded; the previous version is running again."
    else
        echo "Rollback also failed. Check: docker logs $CONTAINER"
    fi
fi
exit 1
