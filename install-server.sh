#!/bin/bash
# Install C101 on a Linux server using systemd.
set -euo pipefail

if [[ $# != 1 || ${1:-} == --help ]]; then
    printf 'Usage: sudo bash install-server.sh STAFF_LINUX_USERNAME\n'
    [[ ${1:-} == --help ]] && exit 0
    exit 2
fi
if (( EUID != 0 )); then
    printf 'Run this installer with sudo.\n' >&2
    exit 1
fi

staff=$1
account=c101svc
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
install_dir=/opt/c101
state_dir=/var/lib/c101

if [[ ! -x /usr/bin/python3 || ! -d /run/systemd/system ]]; then
    printf 'This installer needs /usr/bin/python3 and a running systemd.\n' >&2
    exit 1
fi
if ! getent passwd "$staff" >/dev/null || [[ $staff == "$account" ]]; then
    printf 'Specify an existing staff Linux username other than %s.\n' "$account" >&2
    exit 1
fi

if ! getent passwd "$account" >/dev/null; then
    useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$account"
fi
install -d -o root -g root -m 0755 "$install_dir"
install -o root -g root -m 0755 "$source_dir/C101" "$install_dir/C101"
install -o root -g root -m 0644 "$source_dir/store.py" "$source_dir/runner.py" "$install_dir/"
ln -sfnT "$install_dir/C101" /usr/local/bin/C101

install -d -o "$account" -g "$(id -gn "$account")" -m 0700 "$state_dir"
if [[ ! -f $state_dir/data/course.db ]]; then
    runuser -u "$account" -- /usr/bin/python3 "$install_dir/C101" admin setup \
        --data "$state_dir/data" --staff "$staff"
else
    printf 'Keeping the existing course database and staff list.\n'
fi

install -o root -g root -m 0644 "$source_dir/c101.service" /etc/systemd/system/c101.service
systemctl daemon-reload
systemctl enable c101.service
systemctl restart c101.service
printf 'C101 service started. Run C101 test from a staff or student account.\n'
