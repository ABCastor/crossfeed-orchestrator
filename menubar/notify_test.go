package main

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"
)

func decodeNotices(t *testing.T, raw string) []glanceNotice {
	t.Helper()
	var data snapshot
	if err := json.Unmarshal([]byte(`{"schema":1,"pools":[],"subscription_spend":{},"notices":`+raw+`}`), &data); err != nil {
		t.Fatal(err)
	}
	return data.Notices
}

const usedUpRaw = `[
 {"kind":"auto_reset","text":"Used the weekly reset automatically","at":"2026-11-28T10:00:00Z"},
 {"kind":"used_up","id":"claude/weekly/2026-12-01T09:00:00Z","tab":"claude","title":"Claude weekly used up",
  "text":"Claude weekly used up · 🎟️ 1 reset","resets":{"count":1,"key":"weekly"},"credits":null},
 {"kind":"used_up","id":"codex/weekly/unknown","tab":"codex","title":"Codex weekly used up",
  "text":"Codex weekly used up · 🪙 11,872 credits","resets":null,"credits":{"balance":11872,"unit":"credits"}}]`

func TestTheGlanceNoticesDecodeAndOnlyUsedUpOnesAreAnnounced(t *testing.T) {
	var a announcer
	got := a.fresh(decodeNotices(t, usedUpRaw), "notify")
	if len(got) != 2 || got[0].Tab != "claude" || got[1].Tab != "codex" {
		t.Fatalf("the automatic-use line is not announced; the two used-up windows are: %+v", got)
	}
}

func TestEachWindowIsAnnouncedOncePerNaturalResetAndForgottenWhenItLeaves(t *testing.T) {
	notices := decodeNotices(t, usedUpRaw)
	var a announcer
	if len(a.fresh(notices, "notify")) != 2 {
		t.Fatal("first sight announces both")
	}
	if len(a.fresh(notices, "notify")) != 0 {
		t.Fatal("the same ids are not announced twice")
	}
	if len(a.fresh(notices[:2], "notify")) != 0 { // codex leaves the list
		t.Fatal("nothing new")
	}
	if got := a.fresh(notices, "notify"); len(got) != 1 || got[0].Tab != "codex" {
		t.Fatalf("a window that left and came back is a new one: %+v", got)
	}
	changed := decodeNotices(t, strings.ReplaceAll(usedUpRaw, "2026-12-01T09:00:00Z", "2026-12-08T09:00:00Z"))
	if got := a.fresh(changed, "notify"); len(got) != 1 || got[0].Tab != "claude" {
		t.Fatalf("the next natural reset is a new id: %+v", got)
	}
}

func TestQuietAnnouncesNothingAndAutoAnnouncesLikeNotify(t *testing.T) {
	notices := decodeNotices(t, usedUpRaw)
	var quiet, auto announcer
	if len(quiet.fresh(notices, "quiet")) != 0 {
		t.Fatal("quiet has no notifications")
	}
	if len(auto.fresh(notices, "auto")) != 2 {
		t.Fatal("auto falls back to notify when the glance lists a window")
	}
}

type fakeSender struct{ sent []glanceNotice }

func (f *fakeSender) Send(n glanceNotice) { f.sent = append(f.sent, n) }

func TestTheModeComesFromThePanelPreferencesAndDefaultsToNotify(t *testing.T) {
	for raw, want := range map[string]string{`{}`: "notify", `{"limit_policy":{"mode":"quiet"}}`: "quiet", `{"limit_policy":{"mode":"auto","min_hours":24}}`: "auto",
		`{"limit_policy":{"mode":"loud"}}`: "notify", `{"limit_policy":{}}`: "notify"} {
		var p panelPrefs
		if err := json.Unmarshal([]byte(raw), &p); err != nil {
			t.Fatal(err)
		}
		if p.limitMode() != want {
			t.Errorf("%s: %s, want %s", raw, p.limitMode(), want)
		}
	}
	notices := decodeNotices(t, usedUpRaw)
	var quiet panelPrefs
	quiet.LimitPolicy.Mode = "quiet"
	f := &fakeSender{}
	announce(&announcer{}, f, notices, quiet)
	if len(f.sent) != 0 {
		t.Fatal("quiet sent a notification")
	}
	announce(&announcer{}, f, notices, panelPrefs{})
	if len(f.sent) != 2 {
		t.Fatalf("notify sent %d", len(f.sent))
	}
	announce(&announcer{}, nil, notices, panelPrefs{}) // no notification service: nothing, and nothing breaks
}

func TestANotificationNamesTheWindowAndWhatCanHelp(t *testing.T) {
	notices := decodeNotices(t, usedUpRaw)
	claude := notificationFor(notices[1])
	if claude.Summary != "Claude weekly used up" || claude.Body != "🎟️ 1 reset" {
		t.Fatalf("claude: %+v", claude)
	}
	if !reflect.DeepEqual(claude.Actions, []notifyAction{{"use", "Use", "tab=claude&use=weekly"}}) {
		t.Fatalf("Use opens the reset's confirmation on its tab: %+v", claude.Actions)
	}
	codex := notificationFor(notices[2])
	if codex.Body != "🪙 11,872 credits" || !reflect.DeepEqual(codex.Actions, []notifyAction{{"credits", "Open", "tab=codex"}}) {
		t.Fatalf("codex: %+v", codex)
	}
	both := notificationFor(glanceNotice{Title: "Codex weekly used up", Text: "Codex weekly used up · 🎟️ 2 resets · 🪙 5 credits", Tab: "codex",
		Resets: &struct {
			Count int    `json:"count"`
			Key   string `json:"key"`
		}{2, "weekly-2"}, Credits: &struct {
			Balance float64 `json:"balance"`
			Unit    string  `json:"unit"`
		}{5, "credits"}})
	if both.Body != "🎟️ 2 resets · 🪙 5 credits" || len(both.Actions) != 2 {
		t.Fatalf("both: %+v", both)
	}
}

func TestANotificationNeverPutsAnythingButAPlainHandleInALink(t *testing.T) {
	bad := glanceNotice{Title: "x used up", Text: "x used up · 🎟️ 1 reset", Tab: "claude",
		Resets: &struct {
			Count int    `json:"count"`
			Key   string `json:"key"`
		}{1, "weekly&settings=1#x"}}
	if got := notificationFor(bad); len(got.Actions) != 0 {
		t.Fatalf("a key with markup or separators gets no button: %+v", got.Actions)
	}
	bad.Resets.Key, bad.Tab = "weekly", "../../etc"
	if got := notificationFor(bad); len(got.Actions) != 0 {
		t.Fatalf("a tab that is not an id gets no button: %+v", got.Actions)
	}
}

func TestUsedUpFragmentsLandOnThePanelLikeTheMacAppsDeepLinks(t *testing.T) {
	link := "http://127.0.0.1:8181/login?key=abc"
	got := pageURLAt(link, "/panel", "tab=claude&use=weekly")
	if got != "http://127.0.0.1:8181/login?key=abc&next=%2Fpanel#tab=claude&use=weekly" {
		t.Fatal(got)
	}
}
