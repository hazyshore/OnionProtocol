package desktop

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// Keep the official source list and its shared FTP credentials
// separate from the unprivileged catalog and bind it to this Windows user.
func (a *App) upgradeOfficialSources(ctx context.Context, client *http.Client) ([]string, string, error) {
	name := filepath.Join(a.repository.profile, "upgrade-official-sources.json")
	sources, err := upgradeOfficialList(ctx, client)
	if ctx.Err() != nil {
		return nil, "", ctx.Err()
	}
	if err == nil {
		plain, _ := json.Marshal(sources)
		defer clear(plain)
		sealed, protectErr := windowsUserData(plain, true, "OnionProtocol KKManager sources")
		if protectErr != nil || replaceJSON(name, sealed) != nil {
			return sources, "官方来源已读取，但无法保存加密缓存", nil
		}
		return sources, "", nil
	}
	if cached := cachedOfficialSources(name); len(cached) > 0 {
		return cached, "无法联网读取 KKManager 官方来源，已使用本机加密缓存", nil
	}
	return nil, "", err
}

func cachedOfficialSources(name string) []string {
	var sealed []byte
	var sources []string
	if info, e := os.Lstat(name); e == nil && info.Mode().IsRegular() && info.Size() < 256<<10 && time.Since(info.ModTime()) < 30*24*time.Hour && readJSON(name, &sealed) == nil {
		if plain, e := windowsUserData(sealed, false, ""); e == nil {
			defer clear(plain)
			if json.Unmarshal(plain, &sources) == nil && len(sources) > 0 {
				return sources
			}
		}
	}
	return nil
}

func (a *App) upgradeCheckCache(kind, key string) string {
	return a.repository.upgradeCheckCache(kind, key)
}

func (r *modRepository) upgradeCheckCache(kind, key string) string {
	digest := sha256.Sum256([]byte(kind + "\x00" + key))
	return filepath.Join(r.profile, "upgrade-catalog-cache", fmt.Sprintf("%x.json", digest))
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
	optional := scheme == "ftp" && (strings.HasSuffix(key, "\x00Updates1.xml") || strings.HasSuffix(key, "\x00Updates2.xml"))
	if useCache && !force {
		var raw []byte
		if readFreshUpgradeCache(cache, 12<<20, &raw) {
			if optional && len(raw) == 0 {
				return nil, os.ErrNotExist
			}
			if packs, err := upgradeXML(raw, source); err == nil {
				return packs, nil
			}
		}
	}
	raw, err := read()
	if err != nil {
		if optional && errors.Is(err, os.ErrNotExist) {
			writeUpgradeCheckCache(cache, []byte{})
		}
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

	if !force {
		var records []upgradeRemote
		if readFreshUpgradeCache(cache, 64<<20, &records) && len(records) > 0 {
			valid := true
			for i, record := range records {
				records[i], err = upgradeCachedRemote(record, source)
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

func upgradeCachedRemote(file upgradeRemote, source *url.URL) (upgradeRemote, error) {
	u, err := url.Parse(file.URL)
	if err != nil {
		return file, err
	}
	if u.Scheme == "csb-object" && source.Scheme == "csb" && u.Query().Get("key") != "" && u.Query().Get("source_ref") == upgradeSourceRef(source.String()) {
		file.URL = upgradeS3Object(source, u.Query().Get("key"))
		return file, nil
	}
	if u.User != nil || u.Scheme != source.Scheme || !strings.EqualFold(u.Host, source.Host) {
		return file, fmt.Errorf("cached URL does not match update source")
	}
	u.User = source.User
	file.URL = u.String()
	return file, nil
}
