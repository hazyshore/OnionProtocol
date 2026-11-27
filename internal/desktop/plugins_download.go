package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"io/fs"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
	"unicode"
)

func pluginFilesystemID(pkg string) string {
	return strings.Map(func(r rune) rune {
		if unicode.IsLetter(r) || unicode.IsNumber(r) || strings.ContainsRune("._-", r) {
			return r
		}
		return '_'
	}, pkg)
}

var errPluginPackageIntegrity = errors.New("云端插件包大小或 SHA-256 校验失败")

func (a *App) pluginDownloadPackage(ctx context.Context, cfg pluginCloudConfig, catalog PluginCatalog, release PluginCloudRelease) (string, error) {
	cache, err := filepath.Abs(a.pluginCloudLegacyDir(cfg))
	if err != nil {
		return "", err
	}
	if err = os.MkdirAll(cache, 0o700); err != nil {
		return "", err
	}
	slug := pluginFilesystemID(release.Package)
	digest := strings.ToLower(release.Artifact.SHA)
	if strings.Trim(slug, "._-") == "" || !pluginValidSHA(digest) {
		return "", errPluginPackageIntegrity
	}
	relative := "packages/" + slug + "/" + digest + ".zip"
	file, err := upgradeTarget(cache, relative, true)
	if err != nil {
		return "", err
	}
	state, err := upgradeFileState(ctx, file, true)
	if err != nil {
		return "", err
	}
	if ctx.Err() != nil {
		return "", ctx.Err()
	}
	if state.Exists {
		if state.Size == release.Artifact.Size && state.SHA == digest {
			now := time.Now()
			_ = os.Chtimes(file, now, now)
			return file, nil
		}
		if err = os.Remove(file); err != nil {
			return "", err
		}
	}
	if err = pluginEnsureParent(cache, file); err != nil {
		return "", err
	}
	for range 2 {
		err = a.fetchPluginPackage(ctx, cfg, catalog, release, file)
		if err == nil {
			break
		}
		if ctx.Err() != nil || errors.Is(err, errPluginPackageIntegrity) {
			return "", err
		}
	}
	if err != nil {
		return "", err
	}
	if metadata, e := upgradeTarget(cache, relative+".json", true); e == nil {
		writeUpgradeCheckCache(metadata, map[string]any{"schema": 1, "package_id": release.Package, "release_id": release.ID,
			"version": release.Version, "sha256": digest, "size": release.Artifact.Size, "catalog_sha256": catalog.digest, "downloaded_at": modTimestamp()})
	}
	maxCache := cfg.CacheBytes
	if maxCache <= 0 {
		maxCache = 2 << 30
	}
	pluginTrimCache(filepath.Join(cache, "packages"), file, max(64<<20, maxCache))
	return file, nil
}

func (a *App) fetchPluginPackage(ctx context.Context, cfg pluginCloudConfig, catalog PluginCatalog, release PluginCloudRelease, file string) error {
	var issued struct {
		Ticket string `json:"ticket"`
	}
	payload := map[string]string{"package_id": release.Package, "release_id": release.ID, "artifact_id": release.Artifact.ID, "catalog_sha256": catalog.digest}
	if err := a.pluginAPI(ctx, cfg, "POST", "plugins/ticket", payload, &issued, false); err != nil {
		return err
	}
	if issued.Ticket == "" || len(issued.Ticket) > 2048 || strings.ContainsAny(issued.Ticket, "/\\\r\n") {
		return errors.New("云端下载凭证无效")
	}
	var grant struct {
		URL string `json:"download_url"`
	}
	if err := a.pluginAPI(ctx, cfg, "GET", "plugins/download/"+url.PathEscape(issued.Ticket), nil, &grant, false); err != nil {
		return err
	}
	return shareWriteNew(file, func(out *os.File) error {
		download, cancel := context.WithTimeout(ctx, 5*time.Minute)
		defer cancel()
		res, err := pluginNet(download, a.pluginHTTP(), "GET", grant.URL, nil, nil, -1)
		if err != nil {
			return err
		}
		defer res.Body.Close()
		h := sha256.New()
		r := &upgradeProgressStream{Reader: shareReader{download, res.Body}, onBytes: func(n int64) {
			a.repository.report("正在下载云端插件", int(n), int(release.Artifact.Size), release.Package)
		}}
		n, err := io.Copy(io.MultiWriter(out, h), io.LimitReader(r, release.Artifact.Size+1))
		if err != nil {
			return err
		}
		if n != release.Artifact.Size || !strings.EqualFold(hex.EncodeToString(h.Sum(nil)), release.Artifact.SHA) {
			return errPluginPackageIntegrity
		}
		return nil
	})
}

func pluginTrimCache(root, protected string, ceiling int64) {
	type entry struct {
		file  string
		size  int64
		stamp time.Time
	}
	var files []entry
	var total int64
	// The V2 cache contains one package directory with SHA-256 zip files.
	folders, err := os.ReadDir(root)
	if err != nil {
		return
	}
	for _, dir := range folders {
		if !dir.IsDir() {
			continue
		}
		items, err := os.ReadDir(filepath.Join(root, dir.Name()))
		if err != nil {
			continue
		}
		for _, item := range items {
			if !item.Type().IsRegular() || !strings.HasSuffix(item.Name(), ".zip") || !pluginValidSHA(strings.TrimSuffix(item.Name(), ".zip")) {
				continue
			}
			info, err := item.Info()
			if err != nil || info.Mode()&(fs.ModeIrregular|fs.ModeSymlink) != 0 {
				continue
			}
			total += info.Size()
			files = append(files, entry{filepath.Join(root, dir.Name(), item.Name()), info.Size(), info.ModTime()})
		}
	}
	slices.SortFunc(files, func(a, b entry) int { return a.stamp.Compare(b.stamp) })
	for _, item := range files {
		if total <= ceiling {
			break
		}
		if sameModPath(item.file, protected) {
			continue
		}
		safe, err := pluginInside(root, item.file)
		if err != nil {
			continue
		}
		if err = os.Remove(safe); err == nil {
			total -= item.size
			_ = os.Remove(safe + ".json")
		}
	}
}
