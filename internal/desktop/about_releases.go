package desktop

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strings"
	"time"
)

const (
	releaseRepository = "https://github.com/hazyshore/OnionProtocol/releases"
	releaseFeed       = "https://api.github.com/repos/hazyshore/OnionProtocol/releases?per_page=50"
	maxSetupBytes     = 1 << 30
)

const v3VersionCore = `3\.(0|[1-9][0-9]{0,7})\.(0|[1-9][0-9]{0,7})`

var releaseVersion = regexp.MustCompile(`^` + v3VersionCore + `(-pre\.[1-9][0-9]{0,7})?$`)
var devVersion = regexp.MustCompile(`^` + v3VersionCore + `-dev$`)

// Development builds may receive updates, but never serve as release targets.
func updatableBuild(version string) bool {
	return releaseVersion.MatchString(version) || devVersion.MatchString(version)
}

type githubRelease struct {
	Tag        string `json:"tag_name"`
	Name       string
	Body       string
	Draft      bool
	Prerelease bool
	Published  string `json:"published_at"`
	Assets     []githubAsset
}
type githubAsset struct {
	Name, State, Digest string
	Size                int64
	URL                 string `json:"browser_download_url"`
}

func (a *App) fetchGitHubUpdate(ctx context.Context, cfg aboutUpdateConfig, state AboutUpdate) AboutUpdate {
	client := http.Client{}
	if a.about.client != nil {
		client = *a.about.client
	}
	client.Timeout = 12 * time.Second
	client.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	var releases []githubRelease
	// Newer preview tags must not crowd a stable build off the first page.
	for page := 1; page <= 4; page++ {
		rows, err := readReleasePage(ctx, &client, page)
		if err != nil {
			state.Status, state.Error = "error", err.Error()
			return state
		}
		releases = append(releases, rows...)
		if len(rows) < 50 {
			break
		}
	}
	state = selectRelease(releases, cfg, state)
	if a.about.manualOnly {
		state.CanInstall = false
	}
	return state
}

func readReleasePage(ctx context.Context, client *http.Client, page int) ([]githubRelease, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, fmt.Sprintf("%s&page=%d", releaseFeed, page), nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Accept", "application/vnd.github+json")
	req.Header.Set("User-Agent", "OnionProtocol-V3/"+aboutBuildVersion)
	resp, err := client.Do(req)
	if err != nil {
		return nil, errors.New("无法连接 GitHub，请稍后重试")
	}
	defer resp.Body.Close()
	if resp.StatusCode == 403 || resp.StatusCode == 429 {
		return nil, errors.New("GitHub 暂时限制了请求，请稍后重试")
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("GitHub 返回 HTTP %d", resp.StatusCode)
	}
	const limit = 6 << 20
	data, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	var releases []githubRelease
	if err != nil || len(data) > limit || json.Unmarshal(data, &releases) != nil || releases == nil {
		return nil, errors.New("GitHub 发布信息无效")
	}
	return releases, nil
}

func setupName(version string) string { return "OnionProtocol.V3.Setup-" + version + ".exe" }
func setupURL(version string) string {
	return releaseRepository + "/download/v" + version + "/" + setupName(version)
}

func selectRelease(releases []githubRelease, cfg aboutUpdateConfig, state AboutUpdate) AboutUpdate {
	current, ok := parseAboutVersion(state.Current)
	if !ok {
		state.Status, state.Error = "error", "当前版本号无效"
		return state
	}
	var best *githubRelease
	var latest aboutVersion
	for i := range releases {
		r := &releases[i]
		v, tag := strings.CutPrefix(r.Tag, "v")
		if !tag || r.Draft || !releaseVersion.MatchString(v) || r.Prerelease != strings.Contains(v, "-pre.") || r.Prerelease && cfg.Channel != "preview" {
			continue
		}
		parsed, valid := parseAboutVersion(v)
		if valid && (best == nil || compareAboutVersion(parsed, latest) > 0) {
			best, latest = r, parsed
		}
	}
	if best == nil {
		state.Status = "empty"
		return state
	}
	state.Version = strings.TrimPrefix(best.Tag, "v")
	if compareAboutVersion(latest, current) <= 0 {
		state.Status = "up_to_date"
		return state
	}
	state.Status = "available"
	state.Title = best.Name
	state.ReleaseDate = strings.SplitN(best.Published, "T", 2)[0]
	for _, line := range strings.Split(best.Body, "\n") {
		if clean := strings.TrimSpace(strings.TrimLeft(line, "#*- ")); clean != "" && len(state.Notes) < 7 {
			state.Notes = append(state.Notes, clean)
		}
	}
	state.CanSkip, state.CanDownload = true, true
	state.url = releaseRepository + "/tag/" + best.Tag
	if cfg.SkippedVersion == state.Version {
		state.Status = "ignored"
	}
	for _, asset := range best.Assets {
		if asset.State != "uploaded" || asset.Name != setupName(state.Version) || asset.URL != setupURL(state.Version) {
			continue
		}
		digest, ok := strings.CutPrefix(asset.Digest, "sha256:")
		if !ok || !aboutSHA256.MatchString(digest) || asset.Size <= 0 || asset.Size > maxSetupBytes {
			continue
		}
		state.Total, state.SHA256, state.asset = asset.Size, strings.ToLower(digest), asset.URL
		state.CanInstall = updatableBuild(state.Current)
		break
	}
	return state
}
