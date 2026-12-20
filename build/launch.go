// Linux-only enclave entrypoint, built against gvisor-tap-vsock's vendored netlink.
// No shell, DHCP hooks, host-supplied environment or startup arguments.
package main

import (
	"net"
	"os"
	"os/exec"
	"strings"
	"syscall"

	"github.com/vishvananda/netlink"
	"golang.org/x/sys/unix"
)

func must(err error) {
	if err != nil {
		os.Exit(1)
	}
}

func main() {
	b, err := os.ReadFile("/shim.env")
	must(err)
	settings := strings.Split(strings.TrimSpace(string(b)), "\n")
	must(os.MkdirAll("/dev/net", 0755))
	if _, err := os.Stat("/dev/net/tun"); os.IsNotExist(err) {
		must(unix.Mknod("/dev/net/tun", unix.S_IFCHR|0600, int(unix.Mkdev(10, 200))))
	}
	loop, err := netlink.LinkByName("lo")
	must(err)
	must(netlink.LinkSetUp(loop))
	tap := &netlink.Tuntap{LinkAttrs: netlink.LinkAttrs{Name: "tap0"}, Mode: netlink.TUNTAP_MODE_TAP, Flags: netlink.TUNTAP_NO_PI}
	must(netlink.LinkAdd(tap))
	dev, err := netlink.LinkByName("tap0")
	must(err)
	mac, err := net.ParseMAC("5a:94:ef:e4:0c:ee")
	must(err)
	must(netlink.LinkSetHardwareAddr(dev, mac))
	must(netlink.LinkSetUp(dev))
	addr, err := netlink.ParseAddr("192.168.127.2/24")
	must(err)
	must(netlink.AddrAdd(dev, addr))
	must(netlink.RouteAdd(&netlink.Route{LinkIndex: dev.Attrs().Index, Gw: net.ParseIP("192.168.127.1").To4()}))
	fwd := exec.Command("/gvforwarder", "-preexisting", "-url", "vsock://3:1024/connect")
	fwd.Env = []string{}
	must(fwd.Start())
	must(syscall.Exec("/shim", []string{"/shim"}, settings))
}
