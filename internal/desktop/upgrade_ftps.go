package desktop

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"io"
	"net"
	"net/textproto"
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/jlaffaye/ftp"
)

// BetterRepack publishes shared, read-only ftp:// accounts on port 2121.
// These endpoints return 530 to AUTH TLS before USER is sent. Bind only
// exact accounts from KKManager's official list to this plan. Neither a
// custom URL nor a failed TLS handshake can enable plain FTP.
type upgradePublicFTP map[string]string
type upgradePublicFTPKey struct{}

func upgradeKKManagerFTP(sources []string) upgradePublicFTP {
	out := upgradePublicFTP{}
	for _, src := range sources {
		u, err := upgradeSourceURL(src)
		if err != nil || u.Scheme != "ftp" || u.User == nil || u.Port() != "2121" {
			continue
		}
		switch strings.ToLower(u.Hostname()) {
		case "betterrepack.com", "eus2.betterrepack.com", "eus3.betterrepack.com", "sideload.betterrepack.com":
			out[strings.ToLower(u.Host)] = u.User.String()
		}
	}
	return out
}

func (public upgradePublicFTP) bind(ctx context.Context) context.Context {
	if len(public) == 0 {
		return ctx
	}
	return context.WithValue(ctx, upgradePublicFTPKey{}, public)
}

func upgradeIsPublicFTP(ctx context.Context, u *url.URL) bool {
	public, _ := ctx.Value(upgradePublicFTPKey{}).(upgradePublicFTP)
	account, ok := public[strings.ToLower(u.Host)]
	return ok && u.Scheme == "ftp" && u.User != nil && account == u.User.String()
}

// A single worker owns both the control connection and its passive data
// connection until the server confirms the transfer. Other hosts can run in parallel.
type upgradeFTPSession struct {
	gate            chan struct{}
	roots           *x509.CertPool
	client          *ftp.ServerConn
	control         net.Conn
	account         string
	plain           bool
	ctx             context.Context
	stopControl     func() bool
	blockedAccount  string
	blockedErr      error
	connectFailures int
}

var (
	errUpgradeFTPLogin   = errors.New("FTP 登录被拒绝，请刷新清单和官方来源")
	errUpgradeFTPAuthTLS = errors.New("FTP 服务器拒绝启用 TLS，尚未提交登录信息")
	errUpgradeFTPCert    = errors.New("FTPS 服务器证书验证失败")
)

func (t *upgradeTransfer) ftpSession(host string) *upgradeFTPSession {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.ftp == nil {
		t.ftp = make(map[string]*upgradeFTPSession)
	}
	if t.ftp[host] == nil {
		t.ftp[host] = &upgradeFTPSession{gate: make(chan struct{}, 1)}
	}
	return t.ftp[host]
}

// Called after the download workers have returned.
func (t *upgradeTransfer) closeFTP() {
	for _, s := range t.ftp {
		s.drop()
	}
}

func (s *upgradeFTPSession) drop() {
	if s.stopControl != nil {
		s.stopControl()
		s.stopControl = nil
	}
	if s.control != nil {
		_ = s.control.Close()
	}
	s.client, s.control, s.account = nil, nil, ""
}

type upgradeFTPSocket struct {
	net.Conn
	stop func() bool
}

func (c *upgradeFTPSocket) Close() error {
	c.stop()
	return c.Conn.Close()
}

func (s *upgradeFTPSession) watchControl() {
	c := s.control
	s.stopControl = context.AfterFunc(s.ctx, func() { _ = c.Close() })
}

func (s *upgradeFTPSession) connect(u *url.URL) error {
	if s.blockedErr != nil && s.blockedAccount == u.User.String() {
		return s.blockedErr
	}
	plain := upgradeIsPublicFTP(s.ctx, u)
	if s.client != nil && s.account == u.User.String() && s.plain == plain {
		s.watchControl()
		return nil
	}
	s.drop()
	s.plain = plain
	err := s.login(u)
	if err == nil {
		s.connectFailures = 0
		return nil
	}
	s.drop()
	if s.ctx.Err() != nil {
		return s.ctx.Err()
	}
	// Avoid retrying a rejected login for every file in a large pack.
	// A new batch (including manual retry) starts with a fresh session.
	s.connectFailures++
	if errors.Is(err, errUpgradeFTPLogin) || errors.Is(err, errUpgradeFTPCert) || errors.Is(err, errUpgradeFTPAuthTLS) || s.connectFailures >= 3 {
		s.blockedAccount = u.User.String()
		s.blockedErr = errors.New(err.Error() + "，本批次已停用该连接")
		return s.blockedErr
	}
	return err
}

func (s *upgradeFTPSession) login(u *url.URL) error {
	config := &tls.Config{ServerName: u.Hostname(), RootCAs: s.roots, MinVersion: tls.VersionTLS12, ClientSessionCache: tls.NewLRUClientSessionCache(4)}
	addr := u.Host
	if u.Port() == "" {
		addr = net.JoinHostPort(u.Hostname(), "21")
	}
	// With a custom dialer the FTP library upgrades only the control socket.
	// Wrap passive data sockets here and share the TLS session cache.
	dial := func(network, address string) (net.Conn, error) {
		d := net.Dialer{Timeout: 30 * time.Second}
		c, err := d.DialContext(s.ctx, network, address)
		if err != nil {
			return nil, err
		}
		if s.control == nil {
			s.control = c
			s.watchControl()
			_ = c.SetDeadline(time.Now().Add(60 * time.Second))
			return c, nil
		}
		stop := context.AfterFunc(s.ctx, func() { _ = c.Close() })
		data := &upgradeFTPSocket{c, stop}
		if s.plain {
			return data, nil
		}
		return tls.Client(data, config), nil
	}
	opts := []ftp.DialOption{ftp.DialWithDialFunc(dial), ftp.DialWithShutTimeout(30 * time.Second)}
	if !s.plain {
		opts = append(opts, ftp.DialWithExplicitTLS(config))
	}
	client, err := ftp.Dial(addr, opts...)
	if err != nil {
		var reply *textproto.Error
		if !s.plain && errors.As(err, &reply) && (reply.Code == 530 || reply.Code == 500 || reply.Code == 502 || reply.Code == 504) {
			return errUpgradeFTPAuthTLS
		}
		return upgradeFTPSFailure(err, false)
	}
	password, _ := u.User.Password()
	if err = client.Login(u.User.Username(), password); err != nil {
		return upgradeFTPSFailure(err, true)
	}
	s.client, s.account = client, u.User.String()
	return nil
}

// Protocol replies can contain account names and server paths. Only surface
// the status category, never the raw reply.
func upgradeFTPSFailure(err error, login bool) error {
	var cert *tls.CertificateVerificationError
	var reply *textproto.Error
	var network net.Error
	switch {
	case errors.As(err, &cert):
		return errUpgradeFTPCert
	case errors.As(err, &reply):
		switch reply.Code {
		case 530, 532:
			return errUpgradeFTPLogin
		case 550:
			return os.ErrNotExist
		case 421, 425, 426, 450, 451, 452:
			return transientDownload("FTP 服务器忙或数据连接中断")
		default:
			return errors.New("FTP 服务器拒绝传输请求")
		}
	case errors.As(err, &network) && network.Timeout():
		return transientDownload("FTP 连接或读取超时")
	case errors.Is(err, ftp.ErrInvalidCommand):
		return errors.New("FTP 文件地址无效")
	case login && !errors.As(err, &network) && !errors.Is(err, io.EOF) && !errors.Is(err, io.ErrUnexpectedEOF):
		return errors.New("FTP 登录或连接初始化失败")
	default:
		return transientDownload("FTP 连接中断")
	}
}

type upgradeFTPSReader struct {
	session    *upgradeFTPSession
	source     *url.URL
	path       string
	response   *ftp.Response
	size, read int64
	checksum   bool
	modified   time.Time
	resumed    bool
	limit      int
	started    time.Time
	offset     int64
}

func (r *upgradeFTPSReader) open() error {
	s := r.session
	if err := s.connect(r.source); err != nil {
		return err
	}
	_ = s.control.SetDeadline(time.Now().Add(30 * time.Second))
	if !r.checksum && r.size > 0 && s.client.IsGetTimeSupported() {
		stamp, err := s.client.GetTime(r.path)
		if r.read == 0 && err == nil {
			r.modified = stamp
		}
		if r.read > 0 && (err != nil || !stamp.Equal(r.modified)) {
			return transientDownload("FTP 远端文件已变化，需要重新下载")
		}
	} else if r.read > 0 && !r.checksum {
		return transientDownload("FTP 无法确认远端版本，需要重新下载")
	}
	return r.retrieve()
}

func (r *upgradeFTPSReader) retrieve() error {
	response, err := r.session.client.RetrFrom(r.path, uint64(r.read))
	if err != nil {
		if r.read > 0 {
			return transientDownload("FTP 续传失败，需要重新下载")
		}
		return upgradeFTPSFailure(err, false)
	}
	r.response = response
	return nil
}

func (r *upgradeFTPSReader) Read(p []byte) (int, error) {
	if len(p) == 0 {
		return 0, nil
	}
	for {
		if r.response == nil {
			return 0, io.EOF
		}
		if r.limit > 0 {
			// Throttle outside the socket deadline and keep cancellation
			// responsive even with a very low user-defined bandwidth limit.
			p = p[:min(len(p), max(1, r.limit/4))]
			due := r.started.Add(time.Duration(float64(r.read-r.offset) / float64(r.limit) * float64(time.Second)))
			if delay := time.Until(due); delay > 0 {
				select {
				case <-r.session.ctx.Done():
					return 0, r.session.ctx.Err()
				case <-time.After(delay):
				}
			}
		}
		_ = r.response.SetDeadline(time.Now().Add(45 * time.Second))
		n, err := r.response.Read(p)
		r.read += int64(n)
		if err == nil {
			return n, nil
		}
		if err != io.EOF {
			r.session.drop()
		}
		endErr := r.response.Close()
		r.response = nil
		if err == io.EOF && endErr == nil && (r.size < 0 || r.read >= r.size) {
			return n, io.EOF
		}
		r.session.drop()
		if e := r.session.ctx.Err(); e != nil {
			return n, e
		}
		// Keep the in-flight hash and staging file. Never splice different nodes
		// or unversioned size-only files together.
		if !r.resumed && r.read > 0 && r.read < r.size && (r.checksum || !r.modified.IsZero()) {
			r.resumed = true
			if e := r.open(); e != nil {
				return n, e
			}
			if n > 0 {
				return n, nil
			}
			continue
		}
		if err == io.EOF && endErr != nil {
			err = endErr
		}
		return n, upgradeFTPSFailure(err, false)
	}
}

func (r *upgradeFTPSReader) Close() error {
	if r.response != nil {
		r.session.drop()
		return r.response.Close()
	}
	return nil
}

func (a *App) upgradeFTPFile(ctx context.Context, u *url.URL, staged string, item UpgradeItem, t *upgradeTransfer, limit int, root string) (string, int64, error) {
	s := t.ftpSession(strings.ToLower(u.Host))
	select {
	case s.gate <- struct{}{}:
	case <-ctx.Done():
		return "", 0, ctx.Err()
	}
	s.ctx = ctx
	defer func() {
		if s.stopControl != nil {
			s.stopControl()
			s.stopControl = nil
		}
		s.ctx = nil
		<-s.gate
	}()
	if err := t.wait(ctx); err != nil {
		return "", 0, err
	}
	if s.blockedErr != nil && s.blockedAccount == u.User.String() {
		return "", 0, s.blockedErr
	}
	var partial *upgradePartial
	var offset int64
	started := false
	sha, n, err := a.upgradeCopyVerified(ctx, staged, item, t, func() (io.ReadCloser, error) {
		// FTP paths are relative to the login directory, as in curl's ftp:// URLs.
		r := &upgradeFTPSReader{session: s, source: u, path: strings.TrimPrefix(u.Path, "/"), size: item.RemoteSize, checksum: item.hasRemoteChecksum()}
		if err := s.connect(u); err != nil {
			return nil, err
		}
		_ = s.control.SetDeadline(time.Now().Add(30 * time.Second))
		if !r.checksum && s.client.IsGetTimeSupported() {
			r.modified, _ = s.client.GetTime(r.path)
		}
		var e error
		partial, e = upgradeOpenPartial(ctx, root, item, u.String(), r.modified)
		if e != nil {
			return nil, e
		}
		if partial != nil {
			offset = partial.total
			r.read, r.offset = offset, offset
		}
		_ = s.control.SetDeadline(time.Now().Add(30 * time.Second))
		if err := r.retrieve(); err != nil {
			s.drop()
			return nil, err
		}
		started = true
		r.limit, r.started = limit, time.Now()
		if partial != nil {
			if offset > 0 {
				a.repository.report("正在续传", int(offset), int(item.RemoteSize), item.Path)
			}
			prefix := io.NewSectionReader(partial.file, 0, offset)
			return upgradeResumedStream{io.MultiReader(prefix, io.TeeReader(r, partial)), r}, nil
		}
		return r, nil
	})
	if partial != nil {
		partial.finish(err != nil && (started || ctx.Err() != nil))
	}
	if err == nil && offset > 0 {
		t.mu.Lock()
		if t.resumed == nil {
			t.resumed = map[string]int64{}
		}
		t.resumed[item.ID] = offset
		t.mu.Unlock()
	}
	return sha, n, err
}
