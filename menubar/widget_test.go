//go:build linux

package main

import (
	"bytes"
	"context"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"syscall"
	"testing"
	"time"
)

const fixtureLink = "http://127.0.0.1:8080/login?key=fixture"

func waitFor(t *testing.T, description string, condition func() bool) {
	t.Helper()
	for deadline := time.Now().Add(5 * time.Second); time.Now().Before(deadline); {
		if condition() {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatalf("timed out waiting for %s", description)
}

func script(t *testing.T, path, body string) {
	t.Helper()
	if err := os.WriteFile(path, []byte("#!/bin/sh\n"+body+"\n"), 0700); err != nil {
		t.Fatal(err)
	}
}

func mockWidget(t *testing.T, dir string) string {
	t.Helper()
	path := filepath.Join(dir, "crossfeed-widget")
	script(t, path, `[ "$#" -eq 0 ] || exit 2
IFS= read -r url || exit 2
printf '%s %s\n' "$$" "$url" >> "$WIDGET_CAPTURE"
printf 'ready\n'
exec /bin/sleep 120`)
	return path
}

func TestWidgetStdin(t *testing.T) {
	dir := t.TempDir()
	capture := filepath.Join(dir, "stdin")
	t.Setenv("WIDGET_CAPTURE", capture)
	want := pageURLAt(fixtureLink, "/panel", "tab=claude")
	w, err := startWidget(context.Background(), mockWidget(t, dir), want)
	if err != nil {
		t.Fatal(err)
	}
	defer w.stop()
	in, err := os.ReadFile(capture)
	if err != nil || string(in) != fmt.Sprintf("%d %s\n", w.cmd.Process.Pid, want) {
		t.Fatal("helper did not receive the signed target on stdin")
	}
	for _, name := range []string{"cmdline", "environ"} {
		raw, err := os.ReadFile(fmt.Sprintf("/proc/%d/%s", w.cmd.Process.Pid, name))
		if err != nil {
			t.Fatal(err)
		}
		if bytes.Contains(raw, []byte("key=fixture")) {
			t.Fatalf("launch URL exposed in helper %s", name)
		}
	}
}

func TestWidgetDismissDuringStartup(t *testing.T) {
	path := filepath.Join(t.TempDir(), "crossfeed-widget")
	script(t, path, "IFS= read -r url && exit 0")
	w, err := startWidget(context.Background(), path, fixtureLink)
	if err != nil {
		t.Fatal("a clean dismissal should not request a browser fallback")
	}
	<-w.done
}

func TestWidgetBrowserFallback(t *testing.T) {
	for _, test := range []struct {
		name, helper, browser, prefix string
	}{
		{"missing-helper", "", "xdg-open", ""},
		{"exits-before-ready", "exit 1", "chromium", "--app="},
		{"cannot-exec", "broken", "xdg-open", ""},
	} {
		t.Run(test.name, func(t *testing.T) {
			dir := t.TempDir()
			capture := filepath.Join(dir, "browser")
			t.Setenv("PATH", dir)
			t.Setenv("BROWSER_CAPTURE", capture)
			script(t, filepath.Join(dir, test.browser), `printf '%s\n' "$1" > "$BROWSER_CAPTURE"`)
			helper := filepath.Join(dir, "crossfeed-widget")
			if test.helper == "broken" {
				if err := os.WriteFile(helper, []byte("#!/no-such-interpreter\n"), 0700); err != nil {
					t.Fatal(err)
				}
			} else if test.helper != "" {
				script(t, helper, test.helper)
			}
			ctx, cancel := context.WithCancel(context.Background())
			done := make(chan struct{})
			panel := &panelControl{taps: make(chan struct{}, 1)}
			panel.fragment.Store("tab=codex")
			go func() {
				defer close(done)
				panel.run(ctx, &consoleSession{url: fixtureLink})
			}()
			defer func() { cancel(); <-done }()
			queueTap(panel.taps)
			want := test.prefix + pageURLAt(fixtureLink, "/panel", "tab=codex") + "\n"
			waitFor(t, "signed browser fallback", func() bool {
				raw, _ := os.ReadFile(capture)
				return string(raw) == want
			})
		})
	}
}

func TestPanelSocket(t *testing.T) {
	dir := t.TempDir()
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("XDG_RUNTIME_DIR", dir)
	path := filepath.Join(dir, panelSocket)
	stale, err := net.ListenUnix("unix", &net.UnixAddr{Name: path, Net: "unix"})
	if err != nil {
		t.Fatal(err)
	}
	stale.SetUnlinkOnClose(false)
	_ = stale.Close()

	taps := make(chan struct{}, 1)
	stop, err := listenPanel(taps)
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		if stop != nil {
			stop()
		}
	}()
	fi, err := os.Lstat(path)
	if err != nil || fi.Mode()&os.ModeSocket == 0 || fi.Mode().Perm() != 0600 {
		t.Fatal("expected a Unix socket with mode 0600")
	}
	if closeSecond, err := listenPanel(taps); err == nil {
		closeSecond()
		t.Fatal("a second tray acquired the socket")
	}
	if err := sendPanelToggle(); err != nil {
		t.Fatal(err)
	}
	if err := sendPanelToggle(); err == nil {
		t.Fatal("a full queue acknowledged a toggle")
	}
	select {
	case <-taps:
	default:
		t.Fatal("the listener did not queue a toggle")
	}
	stop()
	stop = nil
	if _, err := os.Lstat(path); !os.IsNotExist(err) {
		t.Fatal("socket was not cleaned up")
	}
	if err := sendPanelToggle(); err == nil {
		t.Fatal("toggle succeeded with no tray")
	}
}

func processExited(pid int) bool {
	return syscall.Kill(pid, 0) == syscall.ESRCH
}
