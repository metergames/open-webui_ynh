# Sourced at the end of the disposable package_check lib/tests.sh.
_open_webui_probe() {
    local mode=$1 id=$2
    $lxc file push ./guest.py "$LXC_NAME/open-webui-probe.py" --quiet || return 1
    printf '%s\n' "$YUNO_PWD" | "$lxc" exec "$LXC_NAME" -T -- \
        python3 /open-webui-probe.py "$mode" "$TEST_USER" "$id"
}

_RUN_YUNOHOST_CMD() {
    local fixture="$TEST_CONTEXT/open-webui-chat-id"
    case "$1" in
        "app upgrade "*|"backup create "*)
            log_info "Seeding a chat as the package_check LDAP user"
            _open_webui_probe seed "" > "$fixture" || return 1
            ;;
    esac
    _ORIGINAL_YUNOHOST_CMD "$@" || return $?
    case "$1" in
        "app upgrade "*|"backup restore "*)
            log_info "Checking readiness, LDAP login and existing chat"
            _open_webui_probe verify "$(cat "$fixture")" || return 1
            ;;
        "app remove "*)
            "$lxc" exec "$LXC_NAME" -- test ! -e /etc/systemd/system/open-webui.service || return 1
            "$lxc" exec "$LXC_NAME" -- test ! -e /var/www/open-webui || return 1
            ;;
    esac
    return 0
}
