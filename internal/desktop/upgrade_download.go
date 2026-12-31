package desktop

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"slices"
	"strings"
	"time"
)

// Only these transport errors may be retried. A disk or verification error
// must never trigger a loop against the same source.
type transientDownload string

func (e transientDownload) Error() string { return string(e) }

func upgradeFTPError(code int) error {
	// Never display curl stderr: it can include login details and remote URLs.
	switch code {
	case 3:
		return errors.New("FTP 文件地址格式无效")
	case 5, 6:
		return transientDownload("FTP 域名或代理解析失败")
	case 7:
		return transientDownload("FTP 服务器连接失败")
	case 9:
		return errors.New("FTP 目录访问被拒绝")
	case 10, 12, 13, 14, 15, 30:
		return transientDownload("FTP 数据连接建立失败")
	case 18:
		return transientDownload("FTP 文件传输不完整")
	case 28:
		return transientDownload("FTP 连接或传输超时")
	case 35, 64:
		return errors.New("FTPS 加密连接失败")
	case 60:
		return errors.New("FTPS 服务器证书验证失败")
	case 55, 56, 52:
		return transientDownload("FTP 连接中断")
	case 67:
		return errUpgradeFTPLogin
	case 78:
		return os.ErrNotExist
	default:
		return fmt.Errorf("FTP 文件读取失败（curl %d）", code)
	}
}

// Time out a blocked network read, not the entire download. Waiting at the
// pause gate or writing to disk does not consume the read timeout.
type upgradeNetworkStream struct {
	io.ReadCloser
	cancel  context.CancelFunc
	timeout time.Duration
}

func (s upgradeNetworkStream) Read(p []byte) (int, error) {
	timer := time.AfterFunc(s.timeout, s.cancel)
	n, err := s.ReadCloser.Read(p)
	if !timer.Stop() {
		return n, transientDownload("下载长时间未收到数据")
	}
	if err != nil && err != io.EOF {
		var network net.Error
		if errors.As(err, &network) && network.Timeout() {
			return n, transientDownload("下载超时")
		}
		return n, transientDownload("下载连接中断")
	}
	return n, err
}

func downloadNode(raw string) string {
	u, err := url.Parse(raw)
	if err != nil {
		return ""
	}
	switch u.Scheme {
	case "http", "https", "ftp":
		return strings.ToUpper(u.Scheme) + " " + strings.ToLower(u.Host)
	case "csb-object":
		return "对象存储"
	}
	return ""
}

func (r upgradeRemote) addresses() []string {
	var sources []string
	for _, raw := range append([]string{r.URL, r.fallback}, r.alternatives...) {
		if raw != "" && !slices.Contains(sources, raw) {
			sources = append(sources, raw)
		}
	}
	return sources
}

// Reserve before dialing so parallel workers do not all queue for the first
// server. Only reorder peers of the same protocol unless a node is cooling.
func (t *upgradeTransfer) reserveNode(sources []string) string {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.busy == nil {
		t.busy = map[string]int{}
	}
	best := -1
	var selected string
	now := time.Now()
	for i, raw := range sources {
		node := downloadNode(raw)
		if best < 0 {
			best, selected = i, node
			continue
		}
		if selected == "" || node == "" {
			continue
		}
		cool, currentCool := now.Before(t.cooldown[node]), now.Before(t.cooldown[selected])
		protocol, _, _ := strings.Cut(node, " ")
		if currentCool && !cool || currentCool == cool && strings.HasPrefix(selected, protocol+" ") && t.busy[node] < t.busy[selected] {
			best, selected = i, node
		}
	}
	sources[0], sources[best] = sources[best], sources[0]
	t.busy[selected]++
	return selected
}

func (t *upgradeTransfer) recordNode(id, node string, err error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	t.busy[node]--
	if err == nil && node != "" {
		if t.served == nil {
			t.served = map[string]string{}
		}
		t.served[id] = node
	}
	if node == "" || node == "对象存储" {
		return
	}
	var temporary transientDownload
	if err == nil {
		delete(t.cooldown, node)
	} else if errors.As(err, &temporary) {
		if t.cooldown == nil {
			t.cooldown = make(map[string]time.Time)
		}
		t.cooldown[node] = time.Now().Add(time.Minute)
	}
}

// Try each available node before retrying transient errors. Cooldown only
// changes preference within this batch; it never removes the sole source.
func (a *App) upgradeDownload(ctx context.Context, client *http.Client, batch *UpgradeBatch, staged string, item UpgradeItem, transfer *upgradeTransfer, aria string, limit int) (string, int64, error) {
	sources := item.remote.addresses()
	if len(sources) == 0 {
		return "", 0, errors.New("文件缺少下载地址")
	}
	var failures []string
	preferred := -1
	if len(sources) > 1 && strings.HasPrefix(sources[0], "ftp:") {
		preferred = upgradeResumeCandidate(batch.Root, item, sources)
	}
	const rounds = 3
	for round := 0; round < rounds && len(sources) > 0; round++ {
		if round > 0 {
			select {
			case <-ctx.Done():
				return "", 0, ctx.Err()
			case <-time.After(time.Duration(round*round) * 500 * time.Millisecond):
			}
		}
		var retry []string
		for i := range sources {
			if err := transfer.wait(ctx); err != nil {
				return "", 0, err
			}
			candidates := sources[i:]
			if round == 0 && i == 0 && preferred >= 0 {
				sources[0], sources[preferred] = sources[preferred], sources[0]
				candidates = sources[:1]
			}
			node := transfer.reserveNode(candidates)
			raw := sources[i]
			if round > 0 || i > 0 {
				step := "正在切换下载节点"
				if round > 0 {
					step = "正在重试下载"
				}
				a.repository.report(step, 0, 0, node+" · "+item.Path)
			}
			// Keep credentialed FTP on the pooled client so it can enforce
			// the transport policy for the exact source and account.
			u, parseErr := url.Parse(raw)
			pooledFTP := parseErr == nil && u.Scheme == "ftp" && u.User != nil
			if round == 0 && aria != "" && !pooledFTP {
				if cache, err := a.upgradeAriaCache(ctx, batch.Root, aria, raw, item, transfer, limit); err == nil {
					sha, n, e := a.upgradeCopyVerified(ctx, staged, item, transfer, func() (io.ReadCloser, error) { return os.Open(cache) })
					if e == nil {
						_ = os.Remove(cache)
						transfer.recordNode(item.ID, node, nil)
						return sha, n, nil
					}
					if ctx.Err() == nil {
						_ = os.Remove(cache)
						_ = os.Remove(cache + ".aria2")
					}
				}
			}
			if err := transfer.wait(ctx); err != nil {
				transfer.recordNode(item.ID, node, err)
				return "", 0, err
			}
			var sha string
			var size int64
			var err error
			if pooledFTP {
				sha, size, err = a.upgradeFTPFile(ctx, u, staged, item, transfer, limit, batch.Root)
			} else {
				attempt, cancel := context.WithCancel(ctx)
				sha, size, err = a.upgradeCopyVerified(attempt, staged, item, transfer, func() (io.ReadCloser, error) {
					in, e := a.upgradeOpen(attempt, client, raw)
					if e == nil && node != "" && !strings.HasPrefix(node, "FTP ") {
						return upgradeNetworkStream{in, cancel, 45 * time.Second}, nil
					}
					return in, e
				})
				cancel()
			}
			transfer.recordNode(item.ID, node, err)
			if ctx.Err() != nil {
				return "", 0, ctx.Err()
			}
			if err == nil {
				return sha, size, nil
			}
			if node == "" && len(sources) == 1 && round == 0 {
				return "", 0, err
			}
			var temporary transientDownload
			if round+1 < rounds && errors.As(err, &temporary) {
				retry = append(retry, raw)
				continue
			}
			msg := err.Error()
			if errors.Is(err, os.ErrNotExist) {
				msg = "远端文件不存在"
			}
			if round > 0 {
				msg += "（重试后仍失败）"
			}
			failures = append(failures, strings.TrimSpace(node+" · "+msg))
		}
		sources = retry
	}
	return "", 0, errors.New(strings.Join(failures, "；"))
}
