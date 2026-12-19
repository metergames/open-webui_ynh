#!/bin/bash
# Only provision a fresh GitHub-hosted VM. No production or remote Incus access.
set -euo pipefail
[[ $GITHUB_ACTIONS == true && $RUNNER_ENVIRONMENT == github-hosted ]]
[[ $GITHUB_REPOSITORY == metergames/open-webui_ynh && $LAB == "$RUNNER_TEMP/ynh-lab" ]]
[[ -f "$LAB/verified" && ! -e /var/lib/incus/database ]]
free=$(df --output=avail -BG "$RUNNER_TEMP" | tail -1 | tr -dc '0-9')
echo "Available space: $free GiB"
(( free >= 75 )) || { echo "Insufficient space for the stock package and its backups"; exit 1; }

sudo apt-get -qq update
sudo apt-get install -y --no-install-recommends incus incus-client dnsmasq-base btrfs-progs lynx jq \
    python3-bs4 python3-lxml python3-pycurl python3-toml python3-jsonschema \
    python3-pyparsing python3-packaging python3-six python3-pip
sudo modprobe btrfs
sudo systemctl start incus
sudo usermod -aG incus-admin "$USER"
sudo incus admin init --preseed <<'YAML'
config: {}
networks:
  - name: incusbr0
    type: bridge
    config:
      ipv4.address: 10.77.77.1/24
      ipv4.nat: "true"
      ipv6.address: none
storage_pools:
  - name: lab
    driver: btrfs
    config:
      size: 60GiB
profiles:
  - name: default
    devices:
      eth0:
        name: eth0
        network: incusbr0
        type: nic
      root:
        path: /
        pool: lab
        type: disk
YAML

# Permit replies, DNS and DHCP to the bridge. Block private destinations,
# including the cloud metadata endpoint. No external inbound forwarding.
sudo iptables -N YNH_HOST
sudo iptables -A YNH_HOST -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
sudo iptables -A YNH_HOST -p udp --dport 67 -j ACCEPT
for proto in tcp udp; do
    # YunoHost's own resolver may use public nameservers. Keep all of its
    # external DNS on the bridge, including when snapshots are restored.
    sudo iptables -t nat -I PREROUTING -i incusbr0 -p "$proto" --dport 53 -j DNAT --to-destination 10.77.77.1
    sudo iptables -A YNH_HOST -d 10.77.77.1 -p "$proto" --dport 53 -j ACCEPT
done
sudo iptables -A YNH_HOST -j REJECT
sudo iptables -I INPUT -i incusbr0 -j YNH_HOST
sudo iptables -N YNH_EGRESS
for net in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10 168.63.129.16/32; do
    sudo iptables -A YNH_EGRESS -d "$net" -j REJECT
done
sudo iptables -A YNH_EGRESS -p tcp -m multiport --dports 80,443 -j ACCEPT
sudo iptables -A YNH_EGRESS -j REJECT
sudo iptables -I FORWARD -i incusbr0 -j YNH_EGRESS
sudo iptables -I FORWARD -o incusbr0 -j DROP
sudo iptables -I FORWARD -o incusbr0 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
sudo ip6tables -I FORWARD -i incusbr0 -j DROP
sudo ip6tables -I INPUT -i incusbr0 -j DROP

# Pin the official Bookworm stable appci image, even if the remote alias moves.
image=0dbd8108d7cb97543283d28e8423f1255ef03306d02e3901cea7bc93f5414b58
curl -fsSL --proto '=https' --retry 2 --max-time 300 \
    "https://repo.yunohost.org/incus/images/$image.incus_combined.tar.gz" -o "$LAB/guest.tar.gz"
echo "$image  $LAB/guest.tar.gz" | sha256sum --check
sudo incus image import "$LAB/guest.tar.gz" --alias yunohost-bookworm-stable-appci
sudo incus launch yunohost-bookworm-stable-appci probe -c security.privileged=false -c security.nesting=false
sudo incus exec probe -- test -e /etc/yunohost
if ! sudo incus exec probe -- curl -fsS --retry 5 --retry-all-errors --max-time 15 https://pypi.org/simple/ -I -o /dev/null; then
    sudo incus exec probe -- ip -brief address
    sudo incus exec probe -- ip route
    sudo incus exec probe -- grep '^nameserver' /etc/resolv.conf || true
    sudo incus exec probe -- systemctl is-active networking dnsmasq systemd-networkd || true
    sudo iptables -nvL YNH_HOST
    sudo iptables -nvL YNH_EGRESS
    exit 1
fi
sudo incus delete --force probe
