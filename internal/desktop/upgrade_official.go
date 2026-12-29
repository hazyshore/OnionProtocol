package desktop

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"path"
	"strings"
	"sync"
	"time"
)

// Read each official server independently, retaining sources.config ordering
// when merging duplicate GUIDs. Local/custom sources use the existing adapters.
func (a *App) upgradeOfficialPacks(ctx context.Context, client *http.Client, target UpgradeGame, sources []string, force bool) ([]upgradeManifest, []string, error) {
	type result struct {
		packs    []upgradeManifest
		warnings []string
	}
	results := make([]result, len(sources))
	pool := make(chan struct{}, 5)
	var wg sync.WaitGroup
	for i, source := range sources {
		wg.Add(1)
		go func() {
			defer wg.Done()
			select {
			case pool <- struct{}{}:
			case <-ctx.Done():
				return
			}
			defer func() { <-pool }()
			deadline, cancel := context.WithTimeout(ctx, 90*time.Second)
			defer cancel()
			packs, warnings, err := a.upgradeDiscoverOfficial(deadline, client, []string{source}, force)
			if err != nil {
				results[i].warnings = []string{err.Error()}
				return
			}
			u, err := upgradeSourceURL(source)
			if err == nil && upgradeIsPublicFTP(ctx, u) {
				warnings = append(warnings, a.upgradeListOfficialPacks(deadline, client, target, u, packs, force)...)
			}
			results[i] = result{packs, warnings}
		}()
	}
	wg.Wait()
	if ctx.Err() != nil {
		return nil, nil, ctx.Err()
	}
	var packs []upgradeManifest
	var warnings []string
	for _, r := range results {
		packs = append(packs, r.packs...)
		warnings = append(warnings, r.warnings...)
	}
	if len(packs) == 0 {
		if len(warnings) > 0 {
			return nil, warnings, fmt.Errorf("无法读取 KKManager 官方清单 · %s", warnings[0])
		}
		return nil, warnings, errors.New("KKManager 官方来源没有可用清单")
	}
	return packs, warnings, nil
}

// Each game tree contains thousands of directories. Request a single LIST -R
// per top-level directory, then split it using the ServerPath in each XML pack.
func (a *App) upgradeListOfficialPacks(ctx context.Context, client *http.Client, target UpgradeGame, source *url.URL, packs []upgradeManifest, force bool) []string {
	type listing struct {
		files []upgradeRemote
		err   error
	}
	trees := map[string]listing{}
	var warnings []string
	for i := range packs {
		p := &packs[i]
		if ok, _ := upgradeApplies(*p, target); !ok {
			continue
		}
		prefix, err := upgradeRemotePrefix(p.Server)
		if err != nil || prefix == "" {
			p.listErr = err
			continue
		}
		root, tail, _ := strings.Cut(prefix, "/")
		tree, ok := trees[root]
		if !ok {
			a.repository.report("正在读取官方文件列表", i, len(packs), source.Hostname()+" · "+root)
			tree.files, tree.err = a.upgradeOfficialTree(ctx, source, root, force)
			trees[root] = tree
			if tree.err != nil {
				warnings = append(warnings, source.Hostname()+" · "+root+" · "+tree.err.Error())
			}
		}
		p.listErr = tree.err
		if tree.err != nil {
			if ctx.Err() == nil && !errors.Is(tree.err, errUpgradeFTPLogin) && !errors.Is(tree.err, errUpgradeFTPCert) {
				// Fall back only for applicable pack directories. A failed or
				// partial recursive listing is never evidence for removal.
				a.repository.report("正在逐目录读取官方文件", i, len(packs), p.Name)
				p.Extra = false
				p.Files, p.listErr = a.upgradeCachedListing(ctx, client, *p, force)
				if p.listErr == nil && len(p.Files) == 0 {
					p.listErr = errors.New("官方目录没有可用文件")
				}
			}
			continue
		}
		p.Files = []upgradeRemote{}
		for _, file := range tree.files {
			rel, inside := upgradeUnderPrefix(file.Path, tail)
			if !inside || rel == "" || (!p.Recursive && strings.Contains(rel, "/")) {
				continue
			}
			file.Path = rel
			p.Files = append(p.Files, file)
		}
		if p.listErr == nil && len(p.Files) == 0 {
			p.listErr = errors.New("官方目录没有可用文件")
		}
	}
	return warnings
}

func (a *App) upgradeOfficialTree(ctx context.Context, source *url.URL, root string, force bool) ([]upgradeRemote, error) {
	base := *source
	base.Path = strings.TrimRight(base.Path, "/") + "/" + root + "/"
	base.RawPath = ""
	cache := a.upgradeCheckCache("ftp-tree", base.String())
	var data []byte
	if !force && readFreshUpgradeCache(cache, 48<<20, &data) {
		if files, e := upgradeParseOfficialTree(ctx, &base, data); e == nil {
			return files, nil
		}
	}
	timeout, cancel := context.WithTimeout(ctx, 45*time.Second)
	defer cancel()
	in, err := upgradeFTPRequest(timeout, &base, true)
	if err != nil {
		return nil, err
	}
	defer in.Close()
	data, err = upgradeReadLimited(in, 32<<20)
	if err != nil {
		return nil, err
	}
	files, err := upgradeParseOfficialTree(ctx, &base, data)
	if err == nil {
		writeUpgradeCheckCache(cache, data)
	}
	return files, err
}

func upgradeParseOfficialTree(ctx context.Context, base *url.URL, raw []byte) ([]upgradeRemote, error) {
	// A truncated listing must never turn a whole subdirectory into "extra".
	invalid := errors.New("官方 FTP 目录列表不完整或格式不正确")
	if !bytes.HasPrefix(raw, []byte(".:")) || !bytes.HasSuffix(raw, []byte("\n")) {
		return nil, invalid
	}
	expected := map[string]bool{"": true}
	var files []upgradeRemote
	for len(raw) > 0 {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		header, rest, found := bytes.Cut(raw, []byte("\n"))
		name := strings.TrimSuffix(string(header), "\r")
		if !found || !strings.HasSuffix(name, ":") {
			return nil, invalid
		}
		dir, err := upgradeRelative(strings.TrimSuffix(name, ":"), true)
		if err != nil || !expected[dir] {
			return nil, invalid
		}
		delete(expected, dir)
		next := bytes.Index(rest, []byte("\n./"))
		if next < 0 {
			raw = nil
		} else {
			raw, rest = rest[next+1:], rest[:next+1]
		}
		u := *base
		if dir != "" {
			u.Path += dir + "/"
		}
		entries, err := upgradeFTPListing(rest, &u)
		if err != nil {
			return nil, err
		}
		for _, entry := range entries {
			rel := strings.TrimSuffix(strings.TrimPrefix(entry.URL.Path, base.Path), "/")
			if entry.Directory {
				expected[rel] = true
				continue
			}
			if rel == "" || path.Clean(rel) != rel || len(files) >= 200000 {
				return nil, invalid
			}
			files = append(files, upgradeRemote{Path: rel, URL: entry.URL.String(), Size: entry.Size, Modified: entry.Modified})
		}
	}
	if len(expected) != 0 || len(files) == 0 {
		return nil, invalid
	}
	return files, nil
}
