#!/usr/bin/env bash
# Install already source-built host tools. No package/binary downloads.
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
work=${C930_HOST_WORK:-"$root/work/host-runtime"}
prefix="$work/install"
user=${SUDO_USER:-${USER:?}}
for tool in docker dockerd docker-proxy docker-init containerd containerd-shim-runc-v2 ctr runc zsh; do
  test -x "$prefix/bin/$tool" || { echo "Missing source-built tool: $tool" >&2; exit 1; }
done
if systemctl is-active --quiet docker.service; then
  echo 'An existing Docker service is active; preserve it and configure this build separately.' >&2
  exit 1
fi
sudo install -d -m0755 /usr/local/lib/c930/bin
for tool in docker dockerd docker-proxy docker-init containerd containerd-shim-runc-v2 ctr runc; do
  sudo install -m0755 "$prefix/bin/$tool" "/usr/local/lib/c930/bin/$tool"
done
if [[ -e /usr/local/bin/docker && ! -L /usr/local/bin/docker ]]; then
  echo 'Refusing to replace an existing /usr/local/bin/docker binary' >&2
  exit 1
fi
sudo ln -sfn /usr/local/lib/c930/bin/docker /usr/local/bin/docker
sudo groupadd -f docker
sudo usermod -aG docker "$user"
unit=$(mktemp)
trap 'rm -f -- "$unit"' EXIT
cat > "$unit" <<'EOF'
[Unit]
Description=C930 Docker Engine built from local source
After=network-online.target
Wants=network-online.target
[Service]
Type=notify
Environment=PATH=/usr/local/lib/c930/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
ExecStart=/usr/local/lib/c930/bin/dockerd --group=docker
Restart=on-failure
RestartSec=3
Delegate=yes
KillMode=process
LimitNOFILE=infinity
LimitNPROC=infinity
TasksMax=infinity
TimeoutStartSec=0
[Install]
WantedBy=multi-user.target
EOF
sudo install -m0644 "$unit" /etc/systemd/system/c930-docker.service
sudo systemctl daemon-reload
sudo systemctl enable --now c930-docker.service
if [[ ! -e "$HOME/.zshrc" ]]; then
  printf 'source "%s"\n' "$prefix/c930.zshrc" > "$HOME/.zshrc"
  if [[ $EUID -eq 0 ]]; then chown "$user:$(id -gn "$user")" "$HOME/.zshrc"; fi
fi
printf 'export PATH="%s/bin:$PATH"\n' "$prefix" > "$prefix/environment.sh"
echo "HOST_TOOLS_ACTIVATED source $prefix/environment.sh"
echo "Optional default shell: chsh -s $prefix/bin/zsh"
if [[ ${1:-} = --default-shell ]]; then
  grep -Fqx "$prefix/bin/zsh" /etc/shells || printf '%s\n' "$prefix/bin/zsh" | sudo tee -a /etc/shells >/dev/null
  sudo chsh -s "$prefix/bin/zsh" "$user"
fi
