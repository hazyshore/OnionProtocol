package desktop

import (
	"context"
	"crypto/sha256"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"time"
)

func (a *App) upgradeCheckCache(kind, key string) string {
	digest := sha256.Sum256([]byte(kind + "\x00" + key))
	return filepath.Join(a.repository.profile, "upgrade-catalog-cache", fmt.Sprintf("%x.json", digest))
}

func readFreshUpgradeCache(name string, limit int64, out any) bool {
	stat, err := os.Stat(name)
	return err == nil && stat.Mode().IsRegular() && stat.Size() <= limit && time.Since(stat.ModTime()) < 30*time.Minute && readJSON(name, out) == nil
}

func writeUpgradeCheckCache(name string, data any) {
	if tmp, err := stageJSON(name, data); err == nil {
		defer os.Remove(tmp)
		_ = os.Rename(tmp, name)
	}
}

func (a *App) upgradeCachedXML(scheme, key, source string, force bool, read func() ([]byte, error)) ([]upgradeManifest, error) {
	cache := a.upgradeCheckCache("xml", key)
	useCache := scheme == "http" || scheme == "https" || scheme == "ftp" || scheme == "csb"
	if useCache && !force {
		var raw []byte
		if readFreshUpgradeCache(cache, 12<<20, &raw) {
			if packs, err := upgradeXML(raw, source); err == nil {
				return packs, nil
			}
		}
	}
	raw, err := read()
	if err != nil {
		return nil, err
	}
	packs, err := upgradeXML(raw, source)
	if err == nil && useCache {
		writeUpgradeCheckCache(cache, raw)
	}
	return packs, err
}

func (a *App) upgradeCachedListing(ctx context.Context, client *http.Client, pack upgradeManifest, force bool) ([]upgradeRemote, error) {
	source, err := upgradeSourceURL(pack.From)
	if err != nil {
		return nil, err
	}
	cacheable := (source.Scheme == "http" || source.Scheme == "https" || source.Scheme == "ftp" || source.Scheme == "csb") && !upgradeMegaPublic(source)
	if !cacheable {
		return a.upgradeListFiles(ctx, client, pack)
	}
	cache := a.upgradeCheckCache("list", pack.From+"\x00"+pack.GUID+"\x00"+pack.Server+"\x00"+strconv.FormatBool(pack.Recursive))
	ref := upgradeSourceRef(pack.From)
	refs := map[string]string{ref: pack.From}
	if !force {
		var records []upgradeRemote
		if readFreshUpgradeCache(cache, 64<<20, &records) && len(records) > 0 {
			valid := true
			for i, record := range records {
				records[i], err = upgradeMirrorRemote(record, pack, refs)
				if err != nil {
					valid = false
					break
				}
			}
			if valid {
				return records, nil
			}
		}
	}
	files, err := a.upgradeListFiles(ctx, client, pack)
	if err != nil {
		return nil, err
	}
	serialized := make([]upgradeRemote, 0, len(files))
	for _, file := range files {
		u, err := url.Parse(file.URL)
		if err != nil {
			return files, nil
		}
		switch u.Scheme {
		case "http", "https", "ftp":
			if upgradeSensitiveQuery(u) {
				return files, nil
			}
			u.User = nil
		case "csb-object":
			values := url.Values{"key": {u.Query().Get("key")}, "source_ref": {ref}}
			u.RawQuery = values.Encode()
		default:
			return files, nil
		}
		file.URL = u.String()
		serialized = append(serialized, file)
	}
	if len(serialized) > 0 {
		writeUpgradeCheckCache(cache, serialized)
	}
	return files, nil
}
