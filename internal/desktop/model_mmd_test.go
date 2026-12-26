package desktop

import (
	"encoding/json"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestMMDNativeSelection(t *testing.T) {
	var a App
	a.model.id = "current"
	dir := t.TempDir()
	if err := os.Mkdir(filepath.Join(dir, "舞蹈"), 0700); err != nil {
		t.Fatal(err)
	}
	write := func(name, body string) {
		t.Helper()
		if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0600); err != nil {
			t.Fatal(err)
		}
	}
	write("舞蹈/01.VMD", "clip")
	write("舞蹈/02.wav", "sound")
	write("other.png", "not media")
	pick := func() MMDSelection {
		t.Helper()
		s, err := a.prepareMMD("current", true, []string{dir})
		if err != nil || len(s.Files) != 2 || s.Token == "" || s.Files[0].Path != "舞蹈/01.VMD" {
			t.Fatal(s, err)
		}
		b, err := json.Marshal(s)
		if err != nil || strings.Contains(string(b), filepath.Base(dir)) {
			t.Fatalf("unexpected paths %s", b)
		}
		return s
	}
	read := func(token, index, partial string, code int, body string) {
		t.Helper()
		w := httptest.NewRecorder()
		r := httptest.NewRequest("GET", "/model/mmd?token="+token+"&i="+index, nil)
		if partial != "" {
			r.Header.Set("Range", partial)
		}
		a.modelMMDMedia(w, r)
		if w.Code != code || code != 404 && w.Body.String() != body {
			t.Fatalf("index %s: %d %q", index, w.Code, w.Body.String())
		}
	}
	s := pick()
	read(s.Token, "0", "", 200, "clip")
	read(s.Token, "1", "bytes=1-3", 206, "oun")
	read(s.Token, "-1", "", 404, "")
	read(s.Token, "2", "", 404, "")
	read(s.Token, "../other.png", "", 404, "")
	read("invalid", "0", "", 404, "")
	if _, err := a.prepareMMD("stale", true, []string{dir}); err == nil {
		t.Fatal("accepted a stale card")
	}
	if _, err := a.prepareMMD("current", true, []string{t.TempDir()}); err == nil {
		t.Fatal("accepted empty folder")
	}
	read(s.Token, "0", "", 200, "clip")
	write("舞蹈/01.VMD", "changed")
	read(s.Token, "0", "", 404, "")
	next := pick()
	a.ModelReleaseMMD(s.Token)
	read(s.Token, "1", "", 404, "")
	read(next.Token, "1", "", 200, "sound")
	a.ModelStop()
	read(next.Token, "1", "", 404, "")
}
