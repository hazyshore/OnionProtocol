package desktop

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"encoding/xml"
	"errors"
	"io/fs"
	"net/http"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode"

	"golang.org/x/net/html"
)

func upgradeRemotePrefix(raw string) (string, error) {
	return upgradeRelative(strings.Trim(strings.ReplaceAll(raw, "\\", "/"), "/"), true)
}

func upgradeUnderPrefix(name, prefix string) (string, bool) {
	if prefix == "" {
		return name, true
	}
	if len(name) > len(prefix) && strings.EqualFold(name[:len(prefix)], prefix) && name[len(prefix)] == '/' {
		return name[len(prefix)+1:], true
	}
	return "", strings.EqualFold(name, prefix)
}

func (a *App) upgradeListFiles(ctx context.Context, client *http.Client, pack upgradeManifest) ([]upgradeRemote, error) {
	u, err := upgradeSourceURL(pack.From)
	if err != nil {
		return nil, err
	}
	if u.Scheme == "file" {
		return a.upgradeDirectArchive(ctx, u, pack.Server, pack.Recursive)
	}
	if u.Scheme == "mega" || upgradeMegaPublic(u) {
		return a.upgradeMegaList(ctx, u, pack.Server, pack.Recursive)
	}
	prefix, err := upgradeRemotePrefix(pack.Server)
	if err != nil {
		return nil, err
	}
	if prefix == "" {
		return nil, nil
	}
	if u.Scheme == "csb" {
		return upgradeListObjects(ctx, client, u, prefix, pack.Recursive)
	}
	base, err := url.Parse(upgradeJoin(u, prefix+"/"))
	if err != nil {
		return nil, errors.New("服务器目录无效")
	}
	return upgradeWalkRemote(ctx, client, base, pack.Recursive)
}

func upgradeLocalFiles(root, prefix string, recursive bool) ([]upgradeRemote, error) {
	base, err := upgradeTarget(root, prefix, true)
	if err != nil {
		return nil, err
	}
	var files []upgradeRemote
	err = filepath.WalkDir(base, func(file string, entry fs.DirEntry, entryErr error) error {
		if entryErr != nil {
			return entryErr
		}
		if file == base && !entry.IsDir() {
			return errors.New("更新源目录无效")
		}
		if entry.IsDir() {
			if file != base && !recursive {
				return fs.SkipDir
			}
			return nil
		}
		if !entry.Type().IsRegular() {
			return nil
		}
		rel, err := filepath.Rel(base, file)
		if err != nil {
			return err
		}
		relative, err := upgradeRelative(filepath.ToSlash(rel), false)
		if err != nil {
			return err
		}
		stat, err := entry.Info()
		if err != nil {
			return err
		}
		remote := url.URL{Scheme: "file", Path: "/" + filepath.ToSlash(file)}
		files = append(files, upgradeRemote{Path: relative, URL: remote.String(), Size: stat.Size(), Modified: float64(stat.ModTime().Unix())})
		return nil
	})
	return files, err
}

func upgradeListObjects(ctx context.Context, client *http.Client, u *url.URL, server string, recursive bool) ([]upgradeRemote, error) {
	_, sourcePrefix, err := upgradeS3Parts(u)
	if err != nil {
		return nil, err
	}
	prefix := path.Join(sourcePrefix, server)
	params := url.Values{"list-type": {"2"}, "prefix": {prefix + "/"}}
	var files []upgradeRemote
	for attempt := 0; attempt < 2048; attempt++ {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		in, err := upgradeS3(ctx, client, u, "", params)
		if err != nil {
			return nil, err
		}
		data, err := upgradeReadLimited(in, 16<<20)
		in.Close()
		if err != nil {
			return nil, err
		}
		var page struct {
			XMLName   xml.Name `xml:"ListBucketResult"`
			Truncated bool     `xml:"IsTruncated"`
			Token     string   `xml:"NextContinuationToken"`
			Items     []struct {
				Key  string `xml:"Key"`
				Size int64  `xml:"Size"`
				Time string `xml:"LastModified"`
			} `xml:"Contents"`
		}
		if err = xml.Unmarshal(data, &page); err != nil {
			return nil, errors.New("对象存储目录响应无效")
		}
		for _, item := range page.Items {
			relative, ok := upgradeUnderPrefix(item.Key, prefix)
			if !ok || relative == "" || strings.HasSuffix(relative, "/") || (!recursive && strings.Contains(relative, "/")) {
				continue
			}
			modified, _ := time.Parse(time.RFC3339Nano, item.Time)
			files = append(files, upgradeRemote{Path: relative, URL: upgradeS3Object(u, item.Key), Size: item.Size, Modified: upgradeTime(modified)})
		}
		if !page.Truncated {
			return files, nil
		}
		if page.Token == "" || page.Token == params.Get("continuation-token") {
			break
		}
		params.Set("continuation-token", page.Token)
	}
	return nil, errors.New("对象存储目录分页不完整")
}

func upgradeTime(t time.Time) float64 {
	if t.IsZero() {
		return 0
	}
	return float64(t.UnixNano()) / float64(time.Second)
}

type upgradeListingEntry struct {
	URL       *url.URL
	Directory bool
	Size      int64
	Modified  float64
}

func upgradeWalkRemote(ctx context.Context, client *http.Client, base *url.URL, recursive bool) ([]upgradeRemote, error) {
	work := []*url.URL{base}
	seen := map[string]bool{}
	var files []upgradeRemote
	for len(work) > 0 {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		dir := work[0]
		work = work[1:]
		key := dir.Host + dir.Path
		if seen[key] {
			continue
		}
		seen[key] = true
		if len(seen) > 8192 {
			return nil, errors.New("更新源目录数量超出限制")
		}
		data, err := upgradeRead(ctx, client, dir.String(), 16<<20)
		if err != nil {
			return nil, err
		}
		var entries []upgradeListingEntry
		switch dir.Scheme {
		case "ftp":
			entries, err = upgradeFTPListing(data, dir)
		default:
			entries, err = upgradeHTMLListing(data, dir)
		}
		if err != nil {
			return nil, err
		}
		for _, entry := range entries {
			if err := ctx.Err(); err != nil {
				return nil, err
			}
			if entry.URL.Scheme != base.Scheme || !strings.EqualFold(entry.URL.Host, base.Host) {
				continue
			}
			relative, inside := upgradeUnderPrefix(entry.URL.Path, strings.TrimRight(base.Path, "/"))
			if !inside || relative == "" {
				continue
			}
			relative, err := upgradeRelative(relative, false)
			if err != nil {
				continue
			}
			if entry.Directory {
				if recursive {
					work = append(work, entry.URL)
				}
				continue
			}
			if !recursive && strings.Contains(relative, "/") {
				continue
			}
			if entry.Size < 0 && dir.Scheme != "ftp" {
				reqCtx, cancel := context.WithTimeout(ctx, 30*time.Second)
				resp, err := upgradeHTTP(reqCtx, client, http.MethodHead, entry.URL.String())
				if err == nil {
					entry.Size = resp.ContentLength
					if entry.Modified == 0 {
						date, _ := http.ParseTime(resp.Header.Get("Last-Modified"))
						entry.Modified = upgradeTime(date)
					}
					resp.Body.Close()
				}
				cancel()
			}
			files = append(files, upgradeRemote{Path: relative, URL: entry.URL.String(), Size: entry.Size, Modified: entry.Modified})
			if len(files) > 200000 {
				return nil, errors.New("更新源文件数量超出限制")
			}
		}
	}
	return files, nil
}

var upgradeUnixFTP = regexp.MustCompile(`^([d\-l])\S*\s+\d+\s+\S+\s+\S+\s+(\d+)\s+([A-Za-z]{3}\s+\d+\s+\S+)\s+(.*)$`)
var upgradeDOSFTP = regexp.MustCompile(`^(\d\d-\d\d-\d\d(?:\d\d)?)\s+(\d\d:\d\d[AP]M)\s+(<DIR>|\d+)\s+(.*)$`)

func upgradeFTPListing(raw []byte, base *url.URL) ([]upgradeListingEntry, error) {
	var entries []upgradeListingEntry
	for _, line := range strings.Split(string(raw), "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "total ") {
			continue
		}
		var name string
		var size int64
		var modified time.Time
		directory := false
		switch {
		case upgradeUnixFTP.MatchString(line):
			item := upgradeUnixFTP.FindStringSubmatch(line)
			if item[1] == "l" {
				continue
			}
			name = item[4]
			directory = item[1] == "d"
			size, _ = strconv.ParseInt(item[2], 10, 64)
			fields := strings.Fields(item[3])
			if len(fields) == 3 && strings.Contains(fields[2], ":") {
				modified, _ = time.Parse("Jan 2 15:04 2006", strings.Join(fields, " ")+" "+strconv.Itoa(time.Now().Year()))
				if modified.After(time.Now().Add(24 * time.Hour)) {
					modified = modified.AddDate(-1, 0, 0)
				}
			} else {
				modified, _ = time.Parse("Jan 2 2006", strings.Join(fields, " "))
			}
		case upgradeDOSFTP.MatchString(line):
			item := upgradeDOSFTP.FindStringSubmatch(line)
			name = item[4]
			directory = item[3] == "<DIR>"
			size, _ = strconv.ParseInt(item[3], 10, 64)
			modified, _ = time.Parse("01-02-06 03:04PM", item[1]+" "+item[2])
		default:
			return nil, errors.New("FTP 目录格式无法识别")
		}
		if name == "." || name == ".." || strings.ContainsAny(name, "/\\") {
			continue
		}
		remote := *base
		remote.Path = strings.TrimRight(remote.Path, "/") + "/" + name
		if directory {
			remote.Path += "/"
		}
		remote.RawPath = ""
		entries = append(entries, upgradeListingEntry{&remote, directory, size, upgradeTime(modified)})
	}
	return entries, nil
}

func upgradeHTMLListing(raw []byte, base *url.URL) ([]upgradeListingEntry, error) {
	doc, err := html.Parse(bytes.NewReader(raw))
	if err != nil {
		return nil, err
	}
	var entries []upgradeListingEntry
	public := *base
	public.User = nil
	var walk func(*html.Node)
	walk = func(n *html.Node) {
		if n.Type == html.ElementNode && n.Data == "a" {
			href := upgradeHTMLAttr(n, "href")
			if href != "" && !strings.HasPrefix(href, "?") && !strings.HasPrefix(href, "#") {
				u, err := public.Parse(href)
				if err == nil && u.User == nil && strings.EqualFold(u.Host, base.Host) && u.Scheme == base.Scheme {
					u.User, u.Fragment = base.User, ""
					size := int64(-1)
					var modified time.Time
					for parent := n.Parent; parent != nil; parent = parent.Parent {
						if parent.Data != "tr" {
							continue
						}
						for td := parent.FirstChild; td != nil; td = td.NextSibling {
							classes := upgradeHTMLAttr(td, "class")
							text := strings.TrimSpace(upgradeHTMLText(td))
							if strings.Contains(classes, "indexcolsize") {
								if n, err := strconv.ParseInt(text, 10, 64); err == nil && n >= 0 {
									size = n
								}
							}
							if strings.Contains(classes, "indexcollastmod") {
								modified, _ = http.ParseTime(text)
								if modified.IsZero() {
									modified, _ = time.Parse("2006-01-02 15:04", text)
								}
							}
						}
						break
					}
					entries = append(entries, upgradeListingEntry{u, strings.HasSuffix(u.Path, "/"), size, upgradeTime(modified)})
				}
			}
		}
		for child := n.FirstChild; child != nil; child = child.NextSibling {
			walk(child)
		}
	}
	walk(doc)
	return entries, nil
}

func upgradeHTMLAttr(n *html.Node, name string) string {
	for _, attr := range n.Attr {
		if attr.Key == name {
			return attr.Val
		}
	}
	return ""
}

func upgradeHTMLText(n *html.Node) string {
	if n.Type == html.TextNode {
		return n.Data
	}
	var text strings.Builder
	for child := n.FirstChild; child != nil; child = child.NextSibling {
		text.WriteString(upgradeHTMLText(child))
	}
	return text.String()
}

func upgradeBetterName(s string) string {
	return strings.Map(func(r rune) rune {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			return unicode.ToLower(r)
		}
		return -1
	}, s)
}

func upgradeBetterMatches(pack upgradeManifest, files []upgradeRemote) map[string]upgradeRemote {
	names := map[string]bool{}
	for _, name := range []string{pack.Name, path.Base(strings.ReplaceAll(pack.Server, "\\", "/")), path.Base(strings.ReplaceAll(pack.Client, "\\", "/"))} {
		if key := upgradeBetterName(name); key != "" {
			names[key] = true
		}
	}
	out := map[string]upgradeRemote{}
	for _, file := range files {
		parts := strings.Split(file.Path, "/")
		for i, part := range parts[:len(parts)-1] {
			if !names[upgradeBetterName(part)] {
				continue
			}
			file.Path = strings.Join(parts[i+1:], "/")
			if _, err := upgradeRelative(file.Path, false); err == nil {
				out[strings.ToLower(file.Path)] = file
			}
			break
		}
	}
	return out
}

func (a *App) upgradeBetterRepack(ctx context.Context, client *http.Client, force bool) ([]upgradeRemote, error) {
	var legacy struct {
		URL string `json:"betterrepack_mirror_url"`
	}
	_ = json.Unmarshal(a.repository.legacy["mod_upgrade"], &legacy)
	address := upgradeFirst(legacy.URL, modConfigString(a.repository.legacy, "mod_upgrade_betterrepack_mirror_url"), upgradeDefaultBetterRepack)
	if u, err := upgradeSourceURL(address); err != nil || (u.Scheme != "https" && u.Scheme != "http") || u.User != nil {
		return nil, errors.New("BetterRepack 清单地址无效")
	}
	cache := filepath.Join(a.repository.profile, "upgrade-betterrepack.json")
	if !force {
		if info, err := os.Stat(cache); err == nil && time.Since(info.ModTime()) < 30*time.Minute && info.Size() < upgradeMaxData {
			var files []upgradeRemote
			if err = readJSON(cache, &files); err == nil && len(files) > 0 {
				return files, nil
			}
		}
	}
	a.repository.report("正在读取 BetterRepack 下载节点", 0, 0, "")
	raw, err := upgradeRead(ctx, client, address, upgradeMaxData)
	if err != nil {
		return nil, err
	}
	scanner := bufio.NewScanner(bytes.NewReader(raw))
	scanner.Buffer(make([]byte, 64<<10), 16<<20)
	var files []upgradeRemote
	for scanner.Scan() {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		var dir struct {
			URL   string `json:"directory_url"`
			Items []struct {
				URL  string          `json:"href"`
				Kind string          `json:"type"`
				Size json.RawMessage `json:"size"`
			} `json:"entries"`
		}
		if json.Unmarshal(scanner.Bytes(), &dir) != nil {
			continue
		}
		base, err := upgradeSourceURL(dir.URL)
		if err != nil || (base.Scheme != "https" && base.Scheme != "http") || base.User != nil {
			continue
		}
		for _, item := range dir.Items {
			u, err := upgradeSourceURL(item.URL)
			if err != nil || !strings.EqualFold(u.Host, base.Host) || u.Scheme != base.Scheme || u.User != nil || strings.EqualFold(item.Kind, "folder") {
				continue
			}
			if _, ok := upgradeUnderPrefix(u.Path, strings.TrimRight(base.Path, "/")); !ok {
				continue
			}
			rel, err := upgradeRelative(strings.TrimLeft(u.Path, "/"), false)
			if err != nil {
				continue
			}
			size := upgradeBetterSize(strings.Trim(string(item.Size), "\""))
			if size >= 0 {
				files = append(files, upgradeRemote{Path: rel, URL: u.String(), Size: size})
			}
		}
	}
	if err := scanner.Err(); err != nil {
		return nil, err
	}
	if len(files) == 0 {
		return nil, errors.New("BetterRepack 清单没有可用文件")
	}
	if stage, err := stageJSON(cache, files); err == nil {
		defer os.Remove(stage)
		_ = os.Rename(stage, cache)
	}
	return files, nil
}

func upgradeBetterSize(value string) int64 {
	s := strings.ToUpper(strings.TrimSpace(value))
	if n, err := strconv.ParseInt(s, 10, 64); err == nil {
		return n
	}
	last := len(s) - 1
	if last > 0 {
		unit := strings.IndexByte("KMGT", s[last])
		if n, err := strconv.ParseFloat(strings.TrimSpace(s[:last]), 64); err == nil && n >= 0 && n < 1e9 && unit >= 0 {
			return int64(n * float64(uint64(1)<<uint(10*(unit+1))))
		}
	}
	return -1
}
