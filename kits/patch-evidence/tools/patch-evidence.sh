#!/bin/sh
# Collect patch evidence from one Debian or Ubuntu host and print it as CSV.
#
#   sh patch-evidence.sh > server1.csv
#   ssh server1 'sh -s' < patch-evidence.sh > evidence/server1.csv
#
# Reads only. Prints to stdout, creates no file on the host, installs nothing,
# refreshes no package list and restarts nothing. Runs as root or as a normal
# user; what a normal user may not read is reported as "could not check".
#
# Exit codes: 0 everything read, 2 at least one check could not be read.
#
# For tests: PATCH_EVIDENCE_ROOT puts a directory in front of every path that
# is read, PATCH_EVIDENCE_NOW (epoch seconds) and PATCH_EVIDENCE_UID replace
# the clock and the user id.

LC_ALL=C
export LC_ALL
R=${PATCH_EVIDENCE_ROOT:-}
UNKNOWN=0
NOT_WINDOWS="Windows check"

clean() { [ -z "$1" ] || printf '%s' "$1" | tr '\r\n\t' '   ' | tr -d '\000-\037' | cut -c1-600 | sed 's/"/""/g; s/^\([=+@-]\)/'"'"'\1/'; }

# row <check> <result> <value> <detail>
row() {
    [ "$2" = "could not check" ] && UNKNOWN=1
    printf '"%s","%s","patch-evidence.sh 1","%s","%s","%s","%s"\n' \
        "$HOST" "$COLLECTED" "$1" "$2" "$(clean "$3")" "$(clean "$4")"
}

iso() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null; }
mtime() { stat -c %Y "$1" 2>/dev/null; }
newer() { if [ "${2:-0}" -gt "${1:-0}" ]; then echo "$2"; else echo "${1:-0}"; fi; }

os_field() {
    f=$R/etc/os-release
    [ -r "$f" ] || f=$R/usr/lib/os-release
    sed -n "s/^$1=//p" "$f" 2>/dev/null | head -n 1 | sed 's/^["'"'"']//; s/["'"'"']$//'
}

read_os() {
    id=$(os_field ID)
    release=$(os_field VERSION_ID)
    [ -n "$release" ] || release=$(os_field VERSION_CODENAME)
    row os_family read linux ""
    if [ -n "$id" ] && [ -n "$release" ]; then
        row os_name read "$(os_field PRETTY_NAME)" ""
        row os_release read "$id $release" ""
    else
        row os_name "could not check" "" "os-release is missing or incomplete"
        row os_release "could not check" "" "os-release is missing or incomplete"
    fi
    row os_revision "not applicable" "" "$NOT_WINDOWS"
}

# Sets CONTAINER to the container type, or to nothing.
read_container() {
    CONTAINER=
    if [ -r "$R/run/systemd/container" ]; then
        CONTAINER=$(head -n 1 "$R/run/systemd/container")
    elif [ -e "$R/.dockerenv" ]; then
        CONTAINER=docker
    elif [ -e "$R/run/.containerenv" ]; then
        CONTAINER=podman
    elif [ -r "$R/proc/1/environ" ]; then
        CONTAINER=$(tr '\000' '\n' < "$R/proc/1/environ" 2>/dev/null | sed -n 's/^container=//p' | head -n 1)
    fi
    if [ -z "$CONTAINER" ]; then
        case $(uname -r) in *[Mm]icrosoft*) CONTAINER=wsl ;; esac
    fi
    if [ -n "$CONTAINER" ]; then
        row container yes "$CONTAINER" "shares the kernel of its host"
    else
        row container no "" "no container marker found"
    fi
}

read_last_start() {
    up=$(sed -n 's/^\([0-9][0-9]*\).*/\1/p' "$R/proc/uptime" 2>/dev/null)
    if [ -n "$up" ]; then
        note=
        [ -n "$CONTAINER" ] && note="from /proc/uptime; some container types show the start of the host here"
        row last_start read "$(iso $((NOW - up)))" "$note"
    else
        row last_start "could not check" "" "/proc/uptime cannot be read"
    fi
}

# Newest package installation or upgrade in the dpkg logs, then the apt logs.
read_last_change() {
    stamp= ; unreadable=
    for f in "$R/var/log/dpkg.log" "$R/var/log/dpkg.log.1" "$R"/var/log/dpkg.log.[2-9].gz "$R"/var/log/dpkg.log.1[0-9].gz; do
        [ -e "$f" ] || continue
        [ -r "$f" ] || { unreadable=1; continue; }
        case $f in *.gz) show="gzip -dc" ;; *) show=cat ;; esac
        stamp=$($show "$f" 2>/dev/null | awk '$3=="install"||$3=="upgrade"{t=$1" "$2} END{print t}')
        [ -n "$stamp" ] && { from="dpkg log"; break; }
    done
    if [ -z "$stamp" ]; then
        for f in "$R/var/log/apt/history.log" "$R"/var/log/apt/history.log.[1-9].gz; do
            [ -e "$f" ] || continue
            [ -r "$f" ] || { unreadable=1; continue; }
            case $f in *.gz) show="gzip -dc" ;; *) show=cat ;; esac
            stamp=$($show "$f" 2>/dev/null | awk '/^Start-Date:/{t=$2" "$3} /^(Install|Upgrade):/{k=t} END{print k}')
            [ -n "$stamp" ] && { from="apt history"; break; }
        done
    fi
    # The logs use the local time of the host.
    when=
    [ -n "$stamp" ] && when=$(date -u -d "@$(date -d "$stamp" +%s 2>/dev/null)" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null)
    if [ -n "$when" ]; then
        row last_update read "$when" "last package installation or upgrade, from the $from"
    elif [ -n "$unreadable" ]; then
        row last_update "could not check" "" "the package logs cannot be read by this user"
    else
        row last_update "could not check" "" "no installation or upgrade in the package logs"
    fi
}

# When were the local package lists last refreshed, and how old is the security list itself?
read_lists() {
    lists=$R/var/lib/apt/lists
    found= ; sec= ; content=0
    for f in "$lists"/*Release; do
        [ -r "$f" ] || continue
        found=1
        # The weekday is left out: some versions of date move a date to that weekday.
        d=$(sed -n 's/^Date: *\([A-Za-z]*, *\)\{0,1\}//p' "$f" | head -n 1)
        [ -n "$d" ] && d=$(date -d "$d" +%s 2>/dev/null)
        [ -n "$d" ] || continue
        content=$(newer "$content" "$d")
        # Oldest security list wins: one repository that stopped refreshing must show.
        case ${f##*/} in
            *esm*) ;;
            *_dists_*-security_*Release|security.debian.org_*Release)
                if [ -z "$sec" ] || [ "$d" -lt "$sec" ]; then sec=$d; fi ;;
        esac
    done
    if [ -z "$found" ]; then
        why="no package lists on this host, so there is nothing to compare with"
        [ -d "$lists" ] && [ ! -r "$lists" ] && why="the package lists cannot be read by this user"
        row package_lists_updated "could not check" "" "$why"
        row security_list_date "could not check" "" "$why"
        return
    fi
    at=$(newer "$content" "$(mtime "$lists")")
    for f in "$R/var/lib/apt/periodic/update-success-stamp" "$R/var/lib/apt/periodic/update-stamp"; do
        at=$(newer "$at" "$(mtime "$f")")
    done
    row package_lists_updated read "$(iso "$at")" "newest sign of a refresh"
    if [ -n "$sec" ]; then
        row security_list_date read "$(iso "$sec")" "date written in the security list by its publisher"
    else
        row security_list_date "could not check" "" "no security source among the package lists"
    fi
}

# apt_read <apt-get|apt-cache> <arguments>
# The cache paths point to a folder that does not exist, so apt builds its cache in
# memory and writes no cache file, even as root.
apt_read() {
    tool=$1; shift
    "$tool" -o Dir::Cache::pkgcache=/nonexistent/pkgcache.bin \
            -o Dir::Cache::srcpkgcache=/nonexistent/srcpkgcache.bin "$@" </dev/null
}

# Lines "kept <package>" and "phased <package>": updates that the simulation leaves out.
left_out() {
    awk '/^The following packages have been kept back:|^Not upgrading:/{k="kept";next}
         /^The following upgrades have been deferred|^Not upgrading yet due to phasing/{k="phased";next}
         /^ /{if(k!="") for(i=1;i<=NF;i++) print k, $i; next}
         {k=""}'
}

# Which of these kept back packages have a security update? Looks at every version above the
# installed one. Returns 1 if apt gave no clear answer for one of them.
kept_security() {
    apt_read apt-cache policy "$@" 2>/dev/null | awk -v want=$# '
        /^[^ ].*:$/{name=substr($0,1,length($0)-1); cand=""; on=0; hit=0; next}
        $1=="Candidate:"{cand=$2; next}
        /^ \*\*\* /{if(name!="" && cand!=""){n++; if(hit) print name}; name=""; on=0; next}
        /^     [^ ]/{if($1==cand) on=1; next}
        on && /-security\//{hit=1}
        END{exit (n!=want)}'
}

# lines <text>: number of lines that are not empty
lines() { printf '%s\n' "$1" | grep -c .; }

# Held packages are counted: a hold hides an update, it does not install it.
# Kept back and deferred updates are counted too: they are not installed either.
read_pending() {
    if ! command -v apt-get >/dev/null 2>&1; then
        row pending_updates "could not check" "" "apt-get not found"
        row pending_security_updates "could not check" "" "apt-get not found"
        return
    fi
    if ! out=$(apt_read apt-get -s -q --ignore-hold -o Debug::NoLocking=true dist-upgrade 2>&1); then
        why=$(printf '%s\n' "$out" | grep '^E:' | head -n 1)
        row pending_updates "could not check" "" "apt-get simulation failed: ${why:-no message}"
        row pending_security_updates "could not check" "" "apt-get simulation failed: ${why:-no message}"
        return
    fi
    inst=$(printf '%s\n' "$out" | awk '$1=="Inst"{print $2}')
    # The archive names stand in the last (...): "(2.36 Debian-Security:12/stable-security [amd64])"
    secure=$(printf '%s\n' "$out" | grep '^Inst ' | grep -i '([^()]*-security[^()]*)' | awk '{print $2}')
    left=$(printf '%s\n' "$out" | left_out)
    kept=$(printf '%s\n' "$left" | sed -n 's/^kept //p')
    phased=$(printf '%s\n' "$left" | sed -n 's/^phased //p')
    # apt's own total: updates that it leaves out without a list we know must not get lost.
    total=$(printf '%s\n' "$out" | sed -n 's/.* and \([0-9][0-9]*\) not upgraded\.$/\1/p' | head -n 1)
    unnamed=$((${total:-0} - $(lines "$left")))
    [ "$unnamed" -gt 0 ] || unnamed=0

    kept_secure= ; unclear=$unnamed
    if [ -n "$kept" ]; then
        # shellcheck disable=SC2086 # one argument per package
        kept_secure=$(kept_security $kept) || unclear=$((unclear + $(lines "$kept")))
    fi
    also=
    [ -n "$kept" ] && also="; kept back: $(printf '%s\n' "$kept" | names 8)"
    [ -n "$phased" ] && also="$also; deferred by phasing: $(printf '%s\n' "$phased" | names 8)"
    [ "$unnamed" -gt 0 ] && also="$also; $unnamed not named by apt"
    # Kept back names first: they stay the longest, so the report can follow them.
    row pending_updates read "$(($(lines "$inst") + $(lines "$left") + unnamed))" \
        "$(printf '%s\n' "$kept" "$phased" "$inst" | names 15)$also"

    s=$(($(lines "$secure") + $(lines "$kept_secure")))
    if [ "$s" = 0 ] && [ "$unclear" -gt 0 ]; then
        row pending_security_updates "could not check" "" \
            "$unclear updates are kept back, and apt does not say whether they are security updates"
        return
    fi
    also=
    [ -n "$kept_secure" ] && also="; kept back: $(printf '%s\n' "$kept_secure" | names 8)"
    row pending_security_updates read "$s" "$(printf '%s\n' "$kept_secure" "$secure" | names 8)$also"
}

# names <n>: the first n names from the input on one line, and how many more there are.
# Stays short enough that clean() never cuts a name or the count.
names() {
    awk -v max="$1" 'NF{n++; if(k==n-1 && n<=max && length(s $1)<500){k=n; s=s (n>1?", ":"") $1}}
                    END{if(n>k) s=s " and " n-k " more"; print s}'
}

# "6.1.0-28-cloud-amd64" -> "cloud-amd64": only kernels of the same kind are compared.
flavour() { printf '%s\n' "$1" | sed -E 's/^[0-9.]+(\+[A-Za-z0-9.~+]+)?(-[0-9][A-Za-z0-9.~+]*)?-//'; }

# When dpkg installed the package of a kernel (Debian, Ubuntu and Proxmox VE names).
kernel_installed() {
    for p in "linux-image-$1" "proxmox-kernel-$1-signed" "proxmox-kernel-$1" "pve-kernel-$1"; do
        mtime "$R/var/lib/dpkg/info/$p.list" && return
    done
}

# Sets KERNEL_SINCE to the time the waiting kernel was installed.
read_kernel() {
    KERNEL_SINCE=
    running=$(uname -r)
    if [ -n "$CONTAINER" ]; then
        why="container ($CONTAINER): the kernel belongs to the host, check it there"
        row kernel_running "not applicable" "" "$why"
        row kernel_newest "not applicable" "" "$why"
        row restart_kernel "not applicable" "" "$why"
        return
    fi
    row kernel_running read "$running" ""
    kind=$(flavour "$running")
    newest=$(for f in "$R"/boot/vmlinuz-*; do
                 [ -e "$f" ] || continue
                 v=${f##*/vmlinuz-}
                 case $v in *.old|*.bak|*.dpkg-*) continue ;; esac
                 [ "$(flavour "$v")" = "$kind" ] && printf '%s\n' "$v"
             done | sort -V | tail -n 1)
    if [ -z "$newest" ]; then
        why="no installed kernel of the kind '$kind' found in /boot"
        row kernel_newest "could not check" "" "$why"
        row restart_kernel "could not check" "" "$why"
        return
    fi
    row kernel_newest read "$newest" "newest of the kind '$kind' in /boot"
    if [ "$newest" != "$running" ]; then
        KERNEL_SINCE=$(kernel_installed "$newest")
        row restart_kernel yes "" "running $running, installed $newest"
        return
    fi
    # Debian can rebuild a kernel under the same name; the build is in uname -v.
    built=$(uname -v | sed -n 's/.* Debian \([^ ]*\).*/\1/p')
    package=$(dpkg-query -W -f '${Version}' "linux-image-$running" 2>/dev/null </dev/null)
    if [ -n "$built" ] && [ -n "$package" ] && [ "$built" != "$package" ]; then
        KERNEL_SINCE=$(kernel_installed "$running")
        row restart_kernel yes "" "running build $built, installed build $package"
    else
        row restart_kernel no "" ""
    fi
}

# Sets FLAG_SINCE.
read_flag() {
    FLAG_SINCE=
    for f in "$R/run/reboot-required" "$R/var/run/reboot-required"; do
        [ -e "$f" ] || continue
        FLAG_SINCE=$(mtime "$f")
        pkgs=$(sort -u "$f.pkgs" 2>/dev/null | tr '\n' ' ')
        row restart_flag yes "" "${pkgs:-the flag names no package}"
        return
    done
    row restart_flag no "" "no reboot-required file"
}

# Services that still run program files or libraries replaced by an update.
read_old_libraries() {
    list= ; hidden=0 ; seen=0
    for d in "$R"/proc/[0-9]*; do
        [ -d "$d" ] || continue
        # More than one number in NSpid: the process belongs to a container on this host.
        nested=$(awk '/^NSpid:/{print (NF>2)}' "$d/status" 2>/dev/null)
        [ "$nested" = 1 ] && continue
        seen=$((seen + 1))
        grep -Eq '^[^ ]+ ..x. .* /(usr|lib|lib32|lib64|bin|sbin|opt)/.* \(deleted\)$' "$d/maps" 2>/dev/null
        case $? in
            0)
                # A service inside a login session counts as that session (user@1000.service).
                unit=$(sed -n 's/.*\/\(user@[0-9]*\.service\).*/\1/p;t
                               s/.*\/\([^/]*\.service\).*/\1/p' "$d/cgroup" 2>/dev/null | tail -n 1)
                [ -n "$unit" ] || unit=$(head -n 1 "$d/comm" 2>/dev/null | tr ' ' '_')
                list="$list${unit:-process-${d##*/}}
" ;;
            1) ;;
            *) [ -d "$d" ] && hidden=$((hidden + 1)) ;;
        esac
    done
    if [ -n "$list" ]; then
        row restart_old_libraries yes "" "$(printf '%s' "$list" | sort -u | names 20 | tr -d ',')"
    elif [ "$seen" = 0 ]; then
        row restart_old_libraries "could not check" "" "no process could be read"
    elif [ "$MYUID" != 0 ]; then
        row restart_old_libraries "could not check" "" "a normal user cannot read all processes; run as root"
    elif [ "$hidden" -gt 0 ]; then
        row restart_old_libraries "could not check" "" "$hidden of $seen processes could not be read"
    else
        row restart_old_libraries no "" "$seen processes read"
    fi
}

read_since() {
    since=
    for t in $KERNEL_SINCE $FLAG_SINCE; do
        if [ -z "$since" ] || [ "$t" -lt "$since" ]; then since=$t; fi
    done
    if [ -n "$since" ]; then
        row restart_since read "$(iso "$since")" ""
    else
        row restart_since "not applicable" "" "no dated restart signal"
    fi
}

main() {
    NOW=${PATCH_EVIDENCE_NOW:-$(date +%s)}
    MYUID=${PATCH_EVIDENCE_UID:-$(id -u)}
    COLLECTED=$(iso "$NOW")
    HOST=$(clean "$(uname -n)")
    if [ -z "$COLLECTED" ] || [ -z "$HOST" ]; then
        echo "error: this script needs GNU date and uname (Debian or Ubuntu)" >&2
        exit 3
    fi
    printf '"host","collected_utc","collector","check","result","value","detail"\n'
    read_os
    read_container
    read_last_start
    read_last_change
    read_lists
    read_pending
    read_kernel
    for c in restart_component_servicing restart_windows_update restart_computer_rename \
             restart_domain_join restart_file_rename; do
        row "$c" "not applicable" "" "$NOT_WINDOWS"
    done
    read_flag
    read_old_libraries
    read_since
    [ "$UNKNOWN" = 0 ] || exit 2
}

# Last line on purpose: with "ssh host 'sh -s'" the whole script is read before anything runs.
main </dev/null
