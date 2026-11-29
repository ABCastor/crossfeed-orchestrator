package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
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

const planResetRaw = `[
 {"kind":"plan_reset","id":"codex:weekly:2026-11-29T11:04:15Z","pool":"codex","window":"weekly","title":"Codex weekly reset","body":"0% used"},
 {"kind":"plan_reset","id":"claude:weekly:2026-11-29T09:00:00Z","pool":"claude","window":"weekly","title":"Claude weekly reset","body":"0% used"},
 {"kind":"plan_reset","id":"","title":"No id"},
 {"kind":"plan_reset","id":"x:y:2026-11-29T09:00:00Z","title":""}]`

var resetClock = time.Date(2026, 11, 29, 11, 30, 0, 0, time.UTC)

func TestAPlanResetIsAnnouncedOncePerIdAndTheSecondReadingSaysNothing(t *testing.T) {
	notices := decodeNotices(t, planResetRaw)
	var a announcer
	got := a.freshResets(notices, "notify", resetClock)
	if len(got) != 2 || got[0].ID != "codex:weekly:2026-11-29T11:04:15Z" {
		t.Fatalf("two complete notices, the empty ones ignored: %+v", got)
	}
	if again := a.freshResets(notices, "notify", resetClock.Add(time.Minute)); len(again) != 0 {
		t.Fatalf("the glance repeats a notice; the tray does not: %+v", again)
	}
	next := decodeNotices(t, strings.ReplaceAll(planResetRaw, "2026-11-29T11:04:15Z", "2026-12-06T11:04:15Z"))
	if got := a.freshResets(next, "notify", resetClock.Add(7*24*time.Hour)); len(got) != 1 || !strings.HasPrefix(got[0].ID, "codex:") {
		t.Fatalf("the next reset has its own id: %+v", got)
	}
}

func TestPlanResetsFollowTheModeQuietSaysNothingAndRemembers(t *testing.T) {
	notices := decodeNotices(t, planResetRaw)
	for _, mode := range []string{"notify", "auto"} {
		var a announcer
		if got := a.freshResets(notices, mode, resetClock); len(got) != 2 {
			t.Fatalf("%s announces: %+v", mode, got)
		}
	}
	var quiet announcer
	if got := quiet.freshResets(notices, "quiet", resetClock); len(got) != 0 {
		t.Fatalf("quiet announced: %+v", got)
	}
	if got := quiet.freshResets(notices, "notify", resetClock); len(got) != 0 {
		t.Fatalf("what quiet heard is not released when the mode changes: %+v", got)
	}
}

func TestAnOldPlanResetIsRememberedNotAnnounced(t *testing.T) {
	notices := decodeNotices(t, planResetRaw)
	var a announcer
	if got := a.freshResets(notices, "notify", resetClock.Add(72*time.Hour)); len(got) != 0 {
		t.Fatalf("three days old is not news: %+v", got)
	}
	if len(a.resets) != 2 {
		t.Fatalf("both are remembered: %v", a.resets)
	}
}

func TestTheToldIdsSurviveARestartAndAreForgottenAfterTheGlanceDoes(t *testing.T) {
	file := filepath.Join(t.TempDir(), "crossfeed", "plan-reset-told.json")
	notices := decodeNotices(t, planResetRaw)
	first := announcer{resetFile: file}
	if len(first.freshResets(notices, "notify", resetClock)) != 2 {
		t.Fatal("first run announces")
	}
	info, err := os.Stat(file)
	if err != nil || info.Mode().Perm() != 0o600 {
		t.Fatalf("the memory is a private file: %v %v", info, err)
	}
	restarted := announcer{resetFile: file}
	if got := restarted.freshResets(notices, "notify", resetClock.Add(time.Hour)); len(got) != 0 {
		t.Fatalf("a restart repeats nothing: %+v", got)
	}
	later := announcer{resetFile: file}
	later.freshResets(nil, "notify", resetClock.Add(16*24*time.Hour))
	if len(later.resets) != 0 {
		t.Fatalf("ids older than the glance keeps them are dropped: %v", later.resets)
	}
}

func TestAPlanResetNotificationIsItsTitleAndBodyWithNoButtons(t *testing.T) {
	n := notificationFor(decodeNotices(t, planResetRaw)[0])
	if n.Summary != "Codex weekly reset" || n.Body != "0% used" || len(n.Actions) != 0 {
		t.Fatalf("%+v", n)
	}
}

func TestAnnounceSendsPlanResetsUnderNotifyAndAutoAndNotUnderQuiet(t *testing.T) {
	recent := strings.NewReplacer("2026-11-29T11:04:15Z", time.Now().UTC().Add(-time.Hour).Format(time.RFC3339),
		"2026-11-29T09:00:00Z", time.Now().UTC().Add(-2*time.Hour).Format(time.RFC3339)).Replace(planResetRaw)
	notices := decodeNotices(t, recent)
	f := &fakeSender{}
	var quiet panelPrefs
	quiet.LimitPolicy.Mode = "quiet"
	announce(&announcer{}, f, notices, quiet)
	if len(f.sent) != 0 {
		t.Fatal("quiet sent a plan reset")
	}
	var auto panelPrefs
	auto.LimitPolicy.Mode = "auto"
	announce(&announcer{}, f, notices, auto)
	if len(f.sent) != 2 {
		t.Fatalf("auto sent %d", len(f.sent))
	}
	announce(&announcer{}, nil, notices, panelPrefs{}) // no notification service: nothing breaks
}
