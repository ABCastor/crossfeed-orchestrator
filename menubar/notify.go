package main

import (
	"context"
	"log"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/godbus/dbus/v5"
)

// Used-up notifications (BR-QUOTA-007). The glance lists each used-up window in `notices` with what can help; the
// tray announces each entry once, through the desktop's freedesktop notification service, when the operator's
// policy (panel.json `limit_policy.mode`) says to. Without the service nothing is announced: the menu and the
// panel still show every limit.

// glanceNotice is one entry of the glance's `notices`; the tray reads only the used-up ones.
type glanceNotice struct {
	Kind   string `json:"kind"`
	ID     string `json:"id"`
	Tab    string `json:"tab"`
	Title  string `json:"title"`
	Text   string `json:"text"`
	Resets *struct {
		Count int    `json:"count"`
		Key   string `json:"key"`
	} `json:"resets"`
	Credits *struct {
		Balance float64 `json:"balance"`
		Unit    string  `json:"unit"`
	} `json:"credits"`
}

// limitMode is the policy's mode: notify when absent or unknown, as panel_prefs.py fills it.
func (p panelPrefs) limitMode() string {
	if oneOf(p.LimitPolicy.Mode, "notify", "quiet", "auto") {
		return p.LimitPolicy.Mode
	}
	return "notify"
}

// A grant is chosen by a short handle; anything else never reaches a URL fragment.
var grantKey = regexp.MustCompile(`^[A-Za-z0-9._:-]{1,80}$`)

// notifyAction is one button on a notification and the panel link it opens.
type notifyAction struct {
	ID, Label, Fragment string
}

// notification is what one used-up entry becomes: the title, the help in fewest words and the actions.
type notification struct {
	Summary, Body string
	Actions       []notifyAction
}

// notificationFor words one entry. Use opens the held reset's own confirmation on its tab (it never spends it); the
// credits action opens the provider's tab. An entry whose tab or key is not a plain handle gets no button.
func notificationFor(n glanceNotice) notification {
	out := notification{Summary: short(n.Title, 80), Body: strings.TrimPrefix(n.Text, n.Title)}
	out.Body = short(strings.TrimPrefix(strings.TrimSpace(out.Body), "·"), 120)
	if !tabID.MatchString(n.Tab) {
		return out
	}
	if n.Resets != nil && n.Resets.Count > 0 && grantKey.MatchString(n.Resets.Key) {
		out.Actions = append(out.Actions, notifyAction{"use", "Use", "tab=" + n.Tab + "&use=" + n.Resets.Key})
	}
	if n.Credits != nil && n.Credits.Balance > 0 {
		out.Actions = append(out.Actions, notifyAction{"credits", "Open", "tab=" + n.Tab})
	}
	return out
}

// announcer remembers which used-up entries it has announced. An entry's id names the window and the natural reset it
// is waiting for, so each is announced once and forgotten when it leaves the list.
type announcer struct {
	seen map[string]bool
}

// fresh returns the entries to announce now: none under quiet, and none already announced.
func (a *announcer) fresh(notices []glanceNotice, mode string) []glanceNotice {
	if a.seen == nil {
		a.seen = map[string]bool{}
	}
	current := map[string]bool{}
	var out []glanceNotice
	for _, n := range notices {
		if n.Kind != "used_up" || n.ID == "" {
			continue
		}
		current[n.ID] = true
		if mode != "quiet" && !a.seen[n.ID] {
			a.seen[n.ID] = true
			out = append(out, n)
		}
	}
	for id := range a.seen {
		if !current[id] {
			delete(a.seen, id)
		}
	}
	return out
}

// sender shows one notification; nil means the desktop has no notification service.
type sender interface {
	Send(n glanceNotice)
}

const (
	notifyName = "org.freedesktop.Notifications"
	notifyPath = dbus.ObjectPath("/org/freedesktop/Notifications")
)

// dbusSender talks to the freedesktop notification service over its own session-bus connection.
type dbusSender struct {
	conn    *dbus.Conn
	open    func(page, fragment string)
	mu      sync.Mutex
	pending map[uint32]notification
}

// newSender is nil when the session bus or the notification service is not there.
func newSender(open func(page, fragment string)) sender {
	conn, err := dbus.SessionBusPrivate()
	if err != nil {
		return nil
	}
	if conn.Auth(nil) != nil || conn.Hello() != nil {
		_ = conn.Close()
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	if conn.Object(notifyName, notifyPath).CallWithContext(ctx, notifyName+".GetCapabilities", 0).Err != nil {
		_ = conn.Close()
		return nil
	}
	s := &dbusSender{conn: conn, open: open, pending: map[uint32]notification{}}
	signals := make(chan *dbus.Signal, 8)
	conn.Signal(signals)
	if conn.AddMatchSignal(dbus.WithMatchObjectPath(notifyPath), dbus.WithMatchInterface(notifyName)) != nil {
		_ = conn.Close()
		return nil
	}
	go s.listen(signals)
	return s
}

func (s *dbusSender) Send(n glanceNotice) {
	note := notificationFor(n)
	actions := []string{}
	for _, a := range note.Actions {
		actions = append(actions, a.ID, a.Label)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	var id uint32
	hints := map[string]dbus.Variant{"urgency": dbus.MakeVariant(byte(1)), "desktop-entry": dbus.MakeVariant("crossfeed")}
	call := s.conn.Object(notifyName, notifyPath).CallWithContext(ctx, notifyName+".Notify", 0,
		"Crossfeed", uint32(0), "", note.Summary, note.Body, actions, hints, int32(-1))
	if call.Err != nil || call.Store(&id) != nil {
		log.Printf("Cannot show the used-up notification: %v", call.Err)
		return
	}
	s.mu.Lock()
	s.pending[id] = note
	s.mu.Unlock()
}

// listen opens the panel for a pressed action; a closed notification is forgotten.
func (s *dbusSender) listen(signals <-chan *dbus.Signal) {
	for sig := range signals {
		if len(sig.Body) < 2 {
			continue
		}
		id, ok := sig.Body[0].(uint32)
		if !ok {
			continue
		}
		switch sig.Name {
		case notifyName + ".ActionInvoked":
			action, _ := sig.Body[1].(string)
			s.mu.Lock()
			note := s.pending[id]
			s.mu.Unlock()
			for _, a := range note.Actions {
				if a.ID == action {
					s.open("/panel", a.Fragment)
				}
			}
		case notifyName + ".NotificationClosed":
			s.mu.Lock()
			delete(s.pending, id)
			s.mu.Unlock()
		}
	}
}

// announce shows the entries that are due, in notify and auto modes; quiet shows none.
func announce(a *announcer, s sender, notices []glanceNotice, p panelPrefs) {
	for _, n := range a.fresh(notices, p.limitMode()) {
		if s != nil {
			s.Send(n)
		}
	}
}
