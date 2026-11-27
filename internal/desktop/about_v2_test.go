package desktop

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func TestAboutAgainstV2(t *testing.T) {
	path := os.Getenv("ONION_TEST_V2_ABOUT")
	if path == "" {
		t.Skip("V2 About reference is not configured")
	}
	var fixture struct {
		Cases []struct {
			Name, Status, Version, DisplayVersion, Title string
			Mandatory, CanSkip, CanDownload              bool
			Payload                                      json.RawMessage
			Config                                       aboutUpdateConfig
			Notes                                        []string
		}
		Tools []AboutTool
	}
	if err := readJSON(path, &fixture); err != nil {
		t.Fatal(err)
	}
	for _, item := range fixture.Cases {
		t.Run(item.Name, func(t *testing.T) {
			server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				if string(item.Payload) == "null" {
					w.WriteHeader(http.StatusServiceUnavailable)
					return
				}
				_, _ = io.WriteString(w, string(item.Payload))
			}))
			defer server.Close()
			config := item.Config
			if config.ManifestURL != "" {
				config.ManifestURL = server.URL
			}
			file := filepath.Join(t.TempDir(), "update-check.json")
			if err := replaceJSON(file, config); err != nil {
				t.Fatal(err)
			}
			app := &App{about: aboutState{file: file, client: server.Client()}}
			actual := app.AboutCheckUpdate()
			if actual.Status != item.Status || actual.Version != item.Version || actual.DisplayVersion != item.DisplayVersion ||
				actual.Title != item.Title || actual.Mandatory != item.Mandatory || actual.CanSkip != item.CanSkip ||
				actual.CanDownload != item.CanDownload || !slices.Equal(actual.Notes, item.Notes) {
				t.Fatalf("V3 result differs from V2: %+v", actual)
			}
		})
	}
	for _, expected := range fixture.Tools {
		actual := aboutToolStatus(expected.Name, expected.Path, expected.Minimum)
		if expected.Status == "warn" {
			expected.Status = "old"
			if expected.Version == "" {
				expected.Status = "unknown"
			}
		}
		if actual != expected {
			t.Errorf("V3 tool %+v differs from V2 %+v", actual, expected)
		}
	}
}
