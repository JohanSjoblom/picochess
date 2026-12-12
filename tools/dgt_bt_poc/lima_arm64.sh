#!/bin/sh
# shellcheck disable=SC2016  # the quoted commands expand inside the VM
# Create a Debian 13 arm64 VM with Lima on Apple Silicon, ready for vm_setup.sh.
# Lima's Debian image boots the cloud kernel, which has no Bluetooth; Debian's generic arm64
# kernel has Bluetooth but not hci_vhci (CONFIG_BT_HCIVHCI is not set). This script switches to
# the generic kernel and builds hci_vhci from that kernel's own source.
# Run on the Mac: sh lima_arm64.sh [name]   (default pico-arm64)
set -eu
NAME=${1:-pico-arm64}

limactl create --name="$NAME" --vm-type=vz --cpus=4 --memory=6 --disk=40 --mount-none --tty=false \
    template://debian-13
limactl start "$NAME"

limactl shell "$NAME" -- sh -c '
    set -e
    export DEBIAN_FRONTEND=noninteractive
    sudo -E apt-get -qq update
    sudo -E apt-get -qq install -y linux-image-arm64 git >/dev/null
    sudo -E apt-get -qq purge -y "linux-image-*cloud*" >/dev/null
'
limactl stop "$NAME"
limactl start "$NAME"

limactl shell "$NAME" -- sh -c '
    set -e
    export DEBIAN_FRONTEND=noninteractive
    case "$(uname -r)" in *cloud*) echo "still on the cloud kernel: $(uname -r)" >&2; exit 1 ;; esac
    series=$(uname -r | cut -d. -f1,2)
    sudo -E apt-get -qq install -y build-essential "linux-headers-$(uname -r)" "linux-source-$series" >/dev/null
    dir=$(mktemp -d)
    cd "$dir"
    tar -xJf "/usr/src/linux-source-$series.tar.xz" --strip-components=3 --wildcards "*/drivers/bluetooth/hci_vhci.c"
    echo "obj-m := hci_vhci.o" > Makefile
    make -s -C "/lib/modules/$(uname -r)/build" M="$dir" modules
    sudo install -D -m 0644 hci_vhci.ko "/lib/modules/$(uname -r)/updates/hci_vhci.ko"
    sudo depmod -a
    sudo modprobe hci_vhci
    echo "kernel $(uname -r), $(ls -l /dev/vhci)"
'
echo "VM $NAME is ready: limactl shell $NAME"
