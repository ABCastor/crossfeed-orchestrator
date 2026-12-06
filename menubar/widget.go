package main

import (
	"bufio"
	"context"
	"errors"
	"io"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync/atomic"
	"syscall"
	"time"
)

func queueTap(taps chan<- struct{}) bool {
	select {
	case taps <- struct{}{}:
		return true
	default:
		return false
	}
}

func widgetPath() string {
	if self, err := os.Executable(); err == nil {
		if path, err := exec.LookPath(filepath.Join(filepath.Dir(self), "crossfeed-widget")); err == nil {
			return path
		}
	}
	path, _ := exec.LookPath("crossfeed-widget")
	return path
}

type widget struct {
	cmd     *exec.Cmd
	done    chan struct{}
	console chan struct{}
	exitErr error // read after done closes
}

// The helper acknowledges startup after it loads the panel. Until then a missing display,
// library or renderer is a launch failure, not a user closing a window.
func startWidget(ctx context.Context, path, target string) (*widget, error) {
	cmd := exec.Command(path)
	cmd.Stdin = strings.NewReader(target + "\n")
	cmd.Stderr = io.Discard
	output, childOutput, err := os.Pipe()
	if err != nil {
		return nil, err
	}
	cmd.Stdout = childOutput
	err = cmd.Start()
	_ = childOutput.Close()
	if err != nil {
		_ = output.Close()
		return nil, err
	}

	w := &widget{cmd: cmd, done: make(chan struct{}), console: make(chan struct{}, 1)}
	ready := make(chan struct{}, 1)
	go func() {
		scanner := bufio.NewScanner(output)
		for scanner.Scan() {
			switch scanner.Text() {
			case "ready":
				queueTap(ready)
			case "console":
				queueTap(w.console)
			}
		}
	}()
	go func() {
		w.exitErr = cmd.Wait()
		_ = output.Close()
		close(w.done)
	}()
	timer := time.NewTimer(12 * time.Second)
	defer timer.Stop()
	select {
	case <-ready:
		return w, nil
	case <-w.done:
		// The user may close the window before the panel finishes loading.
		if w.exitErr == nil {
			return w, nil
		}
		return nil, errors.New("widget exited before opening")
	case <-ctx.Done():
		w.stop()
		return nil, ctx.Err()
	case <-timer.C:
		w.stop()
		return nil, errors.New("widget did not open in time")
	}
}

func (w *widget) stop() {
	_ = w.cmd.Process.Signal(syscall.SIGTERM)
	timer := time.NewTimer(time.Second)
	defer timer.Stop()
	select {
	case <-w.done:
	case <-timer.C:
		_ = w.cmd.Process.Kill()
		<-w.done
	}
}

type panelControl struct {
	taps     chan struct{}
	fragment atomic.Value // string
}

func (panel *panelControl) run(ctx context.Context, session *consoleSession) {
	var current *widget
	defer func() {
		if current != nil {
			current.stop()
		}
	}()
	for {
		var done, console <-chan struct{}
		if current != nil {
			done, console = current.done, current.console
		}
		select {
		case <-ctx.Done():
			return
		case <-done:
			current = nil
		case <-console:
			if session.open(ctx, "/", "") != nil && ctx.Err() == nil {
				log.Print("Cannot open the Crossfeed console")
			}
		case <-panel.taps:
			if current != nil {
				select {
				case <-current.done:
					current = nil
				default:
					current.stop()
					current = nil
					continue
				}
			}
			link, err := session.signed(ctx)
			if err == nil {
				fragment, _ := panel.fragment.Load().(string)
				target := pageURLAt(link, "/panel", fragment)
				if runtime.GOOS == "linux" {
					if path := widgetPath(); path != "" {
						current, _ = startWidget(ctx, path, target)
					}
				}
				if current == nil && ctx.Err() == nil {
					err = openTarget(ctx, target)
				}
			}
			if err != nil && ctx.Err() == nil {
				log.Print("Cannot open the Crossfeed panel")
			}
		}
	}
}
