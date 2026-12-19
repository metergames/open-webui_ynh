# Sourced at the end of the disposable package_check lib/tests.sh.
_open_webui_probe() {
    local mode=$1 id=$2
    $lxc file push ./guest.py "$LXC_NAME/open-webui-probe.py" --quiet || return 1
    printf '%s\n' "$YUNO_PWD" | "$lxc" exec "$LXC_NAME" -T -- \
        python3 /open-webui-probe.py "$mode" "$TEST_USER" "$id"
}

_check_fixture_identity() {
    # Published images may predate the checker's current test password.
    # Only reset the synthetic user in the new, uninstalled appci guest.
    if ! _open_webui_probe identity ""; then
        "$lxc" exec "$LXC_NAME" -- yunohost user update "$TEST_USER" --change-password "$YUNO_PWD" ||
            return 1
        _open_webui_probe identity "" || return 1
    fi
}

_RUN_YUNOHOST_CMD() {
    local fixture="$TEST_CONTEXT/open-webui-chat-id"
    case "$1" in
        "app change-url "*)
            local old_mail
            old_mail=$("$lxc" exec "$LXC_NAME" -- grep '^ADMIN_EMAIL=' /var/www/open-webui/.env) || return 1
            ;;
        "app upgrade "*|"backup create "*)
            log_info "Seeding a chat as the package_check LDAP user"
            # Record a failed fixture separately so the actual package command
            # and proxy checks can still run. Never count this as a full pass.
            if ! _open_webui_probe seed "" > "$fixture"; then
                : > "$fixture"
                SET_RESULT failure chat_seed
            fi
            ;;
    esac
    if ! _ORIGINAL_YUNOHOST_CMD "$@"; then
        case "$1" in
            "app change-url "*) SET_RESULT failure change_url_command ;;
            "app upgrade "*) SET_RESULT failure upgrade_command ;;
            "backup create "*) SET_RESULT failure backup_command ;;
            "backup restore "*)
                SET_RESULT failure "restore_command_${j:?}"
                "$lxc" exec "$LXC_NAME" -- systemctl show open-webui.service -p ExecMainStatus
                "$lxc" exec "$LXC_NAME" -- test -d /var/log/open-webui ||
                    echo "Missing service log directory after restore failure"
                ;;
        esac
        return 1
    fi
    case "$1" in
        "app change-url "*)
            # package_check provides new_domain in TEST_CHANGE_URL.
            if [[ $old_mail == *@* ]] &&
                "$lxc" exec "$LXC_NAME" -- grep -Fxq "$old_mail" /var/www/open-webui/.env &&
                "$lxc" exec "$LXC_NAME" -- grep -Fxq "CORS_ALLOW_ORIGIN='https://${new_domain:?}'" /var/www/open-webui/.env; then
                SET_RESULT success domain_config
            else
                SET_RESULT failure domain_config
                return 1
            fi
            ;;
        "app upgrade "*|"backup restore "*)
            if [[ -s "$fixture" ]]; then
                log_info "Checking readiness, LDAP login and existing chat"
                if _open_webui_probe verify "$(cat "$fixture")" > /dev/null; then
                    # The pinned checker uses j=0 and j=1 for its two restores.
                    local restore_index=0
                    if [[ $1 == "backup restore "* ]]; then restore_index=${j:?}; fi
                    SET_RESULT success "chat_verified_$restore_index"
                else
                    SET_RESULT failure chat_verify
                fi
            fi
            ;;
        "app remove "*)
            "$lxc" exec "$LXC_NAME" -- test ! -e /etc/systemd/system/open-webui.service &&
                "$lxc" exec "$LXC_NAME" -- test ! -e /var/www/open-webui ||
                { SET_RESULT failure removal; return 1; }
            SET_RESULT success removal
            ;;
    esac
    return 0
}
