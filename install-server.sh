#!/bin/dash
# Install C101 on a Linux server using systemd.
set -eu

if [ "$#" -ne 1 ] || [ "${1:-}" = --help ]; then
    printf 'Usage: sudo dash install-server.sh STAFF_LINUX_USERNAME\n'
    [ "${1:-}" = --help ] && exit 0
    exit 2
fi
if [ "$(id -u)" -ne 0 ]; then
    printf 'Run this installer with sudo.\n' >&2
    exit 1
fi

staff=$1
account=c101svc
source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
install_dir=/opt/c101
state_dir=/var/lib/c101

# Never replace a legacy database installation with an empty course tree.
if [ ! -e "$state_dir/C101" ] && [ -f "$state_dir/data/course.db" ]; then
    printf 'Found an older SQLite course at %s/data/course.db.\n' "$state_dir" >&2
    printf 'Export or migrate its submissions before upgrading; no files have been changed.\n' >&2
    exit 1
fi

if [ ! -x /usr/bin/python3 ] || [ ! -d /run/systemd/system ]; then
    printf 'This installer needs /usr/bin/python3 and a running systemd.\n' >&2
    exit 1
fi
if ! getent passwd "$staff" >/dev/null || [ "$staff" = "$account" ]; then
    printf 'Specify an existing staff Linux username other than %s.\n' "$account" >&2
    exit 1
fi

if ! getent passwd "$account" >/dev/null; then
    useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$account"
fi
install -d -o root -g root -m 0755 "$install_dir"
install -o root -g root -m 0755 "$source_dir/C101" "$install_dir/C101"
install -o root -g root -m 0644 "$source_dir/store.py" "$source_dir/runner.py" "$install_dir/"
install -o root -g root -m 0644 "$source_dir/progress.py" "$install_dir/"
install -o root -g root -m 0644 "$source_dir/compare-output.sh" "$install_dir/"
ln -sfnT "$install_dir/C101" /usr/local/bin/C101

install -d -o "$account" -g "$(id -gn "$account")" -m 0700 "$state_dir"
course_dir=$state_dir/C101
if [ ! -e "$course_dir" ]; then
    runuser -u "$account" -- /usr/bin/python3 "$install_dir/C101" admin setup \
        --data "$course_dir" --staff "$staff"
else
    printf 'Keeping the existing course files and staff list.\n'
fi

install -o root -g root -m 0644 "$source_dir/c101.service" /etc/systemd/system/c101.service
systemctl daemon-reload
systemctl enable c101.service
systemctl restart c101.service
attempt=0
while [ "$attempt" -lt 30 ]; do
    if [ -S /run/c101/course.sock ] &&
        C101_SOCKET=/run/c101/course.sock /usr/bin/python3 "$install_dir/C101" test >/dev/null 2>&1; then
        printf 'C101 service is ready. Run C101 test from any course account.\n'
        exit 0
    fi
    attempt=$((attempt + 1))
    sleep 0.2
done
printf 'C101 did not become ready. Check: journalctl -u c101.service -n 30 --no-pager\n' >&2
exit 1
