package main

import (
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"os"
	"path/filepath"
	"syscall"
	"time"
)

const panelSocket = "crossfeed-panel.sock"

func panelRuntimeDir() (string, error) {
	dir := os.Getenv("XDG_RUNTIME_DIR")
	fi, err := os.Stat(dir)
	if !filepath.IsAbs(dir) || err != nil || !fi.IsDir() || fi.Mode().Perm() != 0700 ||
		fi.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		return "", errors.New("Crossfeed needs a private, user-owned XDG_RUNTIME_DIR for its toggle command")
	}
	return dir, nil
}

func listenPanel(taps chan<- struct{}) (func(), error) {
	dir, err := panelRuntimeDir()
	if err != nil {
		log.Print(err)
		return func() {}, nil
	}
	// The lock serializes stale-socket cleanup and prevents a second tray from starting a
	// second console. Keep the lock inode in place so a new owner always locks the same file.
	fd, err := syscall.Open(filepath.Join(dir, "crossfeed-panel.lock"), syscall.O_CREAT|syscall.O_CLOEXEC|syscall.O_NOFOLLOW|syscall.O_RDWR, 0600)
	if err != nil {
		return nil, err
	}
	lock := os.NewFile(uintptr(fd), "panel lock")
	listener, err := bindPanel(dir, lock)
	if err != nil {
		_ = lock.Close()
		return nil, err
	}
	stopped := make(chan struct{})
	go func() {
		defer close(stopped)
		for {
			conn, err := listener.AcceptUnix()
			if err != nil {
				return
			}
			_ = conn.SetDeadline(time.Now().Add(time.Second))
			var request [1]byte
			if _, err := io.ReadFull(conn, request[:]); err == nil && request[0] == 'T' {
				reply := "busy"
				if queueTap(taps) {
					reply = "ok"
				}
				_, _ = io.WriteString(conn, reply)
			}
			_ = conn.Close()
		}
	}()
	return func() {
		_ = listener.Close()
		<-stopped
		_ = lock.Close()
	}, nil
}

func bindPanel(dir string, lock *os.File) (*net.UnixListener, error) {
	if err := syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		if errors.Is(err, syscall.EWOULDBLOCK) {
			return nil, errors.New("Crossfeed is already running")
		}
		return nil, err
	}
	path := filepath.Join(dir, panelSocket)
	if fi, err := os.Lstat(path); err == nil {
		if fi.Mode()&os.ModeSocket == 0 {
			return nil, errors.New("Crossfeed's socket path is not a socket")
		}
		if err := os.Remove(path); err != nil {
			return nil, err
		}
	} else if !os.IsNotExist(err) {
		return nil, err
	}
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: path, Net: "unix"})
	if err != nil {
		return nil, err
	}
	if err := os.Chmod(path, 0600); err != nil {
		_ = listener.Close()
		return nil, err
	}
	return listener, nil
}

func sendPanelToggle() error {
	dir, err := panelRuntimeDir()
	if err != nil {
		return err
	}
	conn, err := net.DialTimeout("unix", filepath.Join(dir, panelSocket), time.Second)
	if err != nil {
		return fmt.Errorf("cannot reach the running Crossfeed tray: %w", err)
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(2 * time.Second))
	if _, err := io.WriteString(conn, "T"); err != nil {
		return err
	}
	reply, err := io.ReadAll(io.LimitReader(conn, 4))
	if err != nil {
		return err
	}
	if string(reply) != "ok" {
		return errors.New("the running Crossfeed tray could not queue a panel toggle")
	}
	return nil
}
