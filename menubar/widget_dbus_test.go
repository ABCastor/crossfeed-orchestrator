//go:build linux

package main

import (
	"context"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/godbus/dbus/v5"
)

const watcherName = "org.kde.StatusNotifierWatcher"
const itemName = "org.kde.StatusNotifierItem"
const menuName = "com.canonical.dbusmenu"

type registration struct {
	sender dbus.Sender
	path   dbus.ObjectPath
}

type fakeWatcher struct{ registered chan registration }

func (w fakeWatcher) RegisterStatusNotifierItem(sender dbus.Sender, path string) *dbus.Error {
	w.registered <- registration{sender, dbus.ObjectPath(path)}
	return nil
}

func TestTrayProcess(t *testing.T) {
	if os.Getenv("CROSSFEED_TEST_TRAY") != "1" {
		return
	}
	os.Args = []string{"Crossfeed", "-python", "/bin/sh", "-fleetctl", os.Getenv("CROSSFEED_TEST_FLEETCTL")}
	flag.CommandLine = flag.NewFlagSet("Crossfeed", flag.ExitOnError)
	main()
	os.Exit(0)
}

// Run with: dbus-run-session -- env CROSSFEED_DBUS_CONTRACT=1 go test -count=1 -run '^TestTrayDBus$' -v
func TestTrayDBus(t *testing.T) {
	if os.Getenv("CROSSFEED_DBUS_CONTRACT") != "1" {
		t.Skip("requires a disposable dbus-run-session")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	bus, err := dbus.ConnectSessionBus()
	if err != nil {
		t.Fatal(err)
	}
	defer bus.Close()
	w := fakeWatcher{make(chan registration, 4)}
	if err := bus.Export(w, "/StatusNotifierWatcher", watcherName); err != nil {
		t.Fatal(err)
	}
	if reply, err := bus.RequestName(watcherName, dbus.NameFlagDoNotQueue); err != nil || reply != dbus.RequestNameReplyPrimaryOwner {
		t.Fatalf("fixture watcher failed to own its name: %v, %v", reply, err)
	}

	dir := t.TempDir()
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	capture := filepath.Join(dir, "stdin")
	mockWidget(t, dir)
	fleetctl := filepath.Join(dir, "fleetctl")
	script(t, fleetctl, `case "$1" in
console) printf '%s\n' 'Sign-in link for this launch: http://127.0.0.1:8080/login?key=fixture'; exec /bin/sleep 120;;
panel) printf '{}\n';;
glance) printf '{"schema":1,"pools":[],"spend":{}}\n';;
esac`)
	t.Setenv("XDG_RUNTIME_DIR", dir)
	t.Setenv("PATH", dir)
	t.Setenv("WIDGET_CAPTURE", capture)
	t.Setenv("CROSSFEED_TEST_TRAY", "1")
	t.Setenv("CROSSFEED_TEST_FLEETCTL", fleetctl)
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	tray := exec.CommandContext(ctx, exe, "-test.run=^TestTrayProcess$")
	tray.Stderr = os.Stderr
	if err := tray.Start(); err != nil {
		t.Fatal(err)
	}
	exited := make(chan error, 1)
	go func() { exited <- tray.Wait() }()
	defer func() {
		_ = tray.Process.Signal(os.Interrupt)
		select {
		case err := <-exited:
			if err != nil {
				t.Errorf("tray did not shut down cleanly: %v", err)
			}
		case <-ctx.Done():
			t.Error("tray did not shut down in time")
		}
	}()

	var reg registration
	select {
	case reg = <-w.registered:
	case <-ctx.Done():
		t.Fatal("the tray did not register a StatusNotifierItem")
	}
	if reg.path != "/StatusNotifierItem" {
		t.Fatalf("unexpected SNI path: %s", reg.path)
	}
	item := bus.Object(string(reg.sender), reg.path)
	isMenu, err := item.GetProperty(itemName + ".ItemIsMenu")
	if err != nil || isMenu.Value() != false {
		t.Fatal("primary activation is not advertised")
	}
	menuPath, err := item.GetProperty(itemName + ".Menu")
	if err != nil {
		t.Fatal(err)
	}
	menu := bus.Object(string(reg.sender), menuPath.Value().(dbus.ObjectPath))
	activate := func() {
		t.Helper()
		if err := item.CallWithContext(ctx, itemName+".Activate", 0, int32(0), int32(0)).Err; err != nil {
			t.Fatal(err)
		}
	}
	clickMenu := func(label string) {
		t.Helper()
		type layout struct {
			ID       int32
			Props    map[string]dbus.Variant
			Children []dbus.Variant
		}
		var root layout
		var revision uint32
		if err := menu.CallWithContext(ctx, menuName+".GetLayout", 0, int32(0), int32(1), []string{"label"}).Store(&revision, &root); err != nil {
			t.Fatal(err)
		}
		for _, raw := range root.Children {
			var child layout
			if err := raw.Store(&child); err != nil {
				t.Fatal(err)
			}
			if child.Props["label"].Value() == label {
				err := menu.CallWithContext(ctx, menuName+".Event", 0, child.ID, "clicked", dbus.MakeVariant(int32(0)), uint32(0)).Err
				if err != nil {
					t.Fatal(err)
				}
				return
			}
		}
		t.Fatalf("no %q in DBusMenu", label)
	}
	opened := func(count int) int {
		t.Helper()
		var result int
		waitFor(t, "one widget handoff", func() bool {
			raw, _ := os.ReadFile(capture)
			lines := strings.Split(strings.TrimSpace(string(raw)), "\n")
			if len(lines) != count {
				return false
			}
			var target string
			_, err := fmt.Sscan(lines[count-1], &result, &target)
			return err == nil && target == pageURL(fixtureLink, "/panel")
		})
		return result
	}
	activate()
	first := opened(1)
	activate()
	waitFor(t, "Activate to dismiss the widget", func() bool { return processExited(first) })

	clickMenu("Open panel")
	second := opened(2)
	if err := sendPanelToggle(); err != nil {
		t.Fatal(err)
	}
	waitFor(t, "socket toggle to dismiss the widget", func() bool { return processExited(second) })

	clickMenu("Open panel")
	third := opened(3)
	clickMenu("Open panel")
	waitFor(t, "Open panel to dismiss the widget", func() bool { return processExited(third) })
}
