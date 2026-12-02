#!/bin/sh
# Writes the LAN listener's host settings into /tmp/nginx (the root
# filesystem is read-only). With ALLOWED_HOSTS unset, 8080 answers any
# Host. With ALLOWED_HOSTS="pi.local,192.168.1.50", only those names are
# served and other Host headers get no response (444).
set -eu
dir=/tmp/nginx
mkdir -p "$dir"
hosts=$(printf '%s' "${ALLOWED_HOSTS:-}" | tr ',' ' ' | xargs)
if [ -z "$hosts" ]; then
    echo "listen 8080 default_server;" > "$dir/lan-listen.conf"
    : > "$dir/lan-default.conf"
    exit 0
fi
for h in $hosts; do
    case "$h" in
        *[!A-Za-z0-9.:_-]*)
            echo "40-realtor-hosts.sh: invalid host '$h' in ALLOWED_HOSTS" >&2
            exit 1 ;;
    esac
done
printf 'listen 8080;\nserver_name %s;\n' "$hosts" > "$dir/lan-listen.conf"
printf 'server {\n    listen 8080 default_server;\n    return 444;\n}\n' > "$dir/lan-default.conf"
echo "40-realtor-hosts.sh: LAN listener limited to: $hosts"
